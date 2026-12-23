import unittest
from io import BytesIO
from unittest.mock import patch

from ptitesondes_bnf_ccfr_schema_probe import fetch_export, inspect_schema, URL


class CCFrSchemaProbeTests(unittest.TestCase):
    def test_schema_counts_never_emit_record_values(self):
        raw = b'<collection><library><name>PRIVATE NAME</name><street>PRIVATE STREET</street></library><library><name>OTHER</name></library></collection>'
        result = inspect_schema(raw)
        self.assertEqual(result["schema_paths"]["collection/library"], 2)
        self.assertEqual(result["schema_paths"]["collection/library/name"], 2)
        self.assertNotIn("PRIVATE", str(result))
        self.assertFalse(result["publication_ready"])
        self.assertEqual(result["public_writes"], 0)

    def test_reject_unsafe_malformed_and_overbudget(self):
        for raw in (b'<!DOCTYPE root [<!ENTITY e "x">]><root>&e;</root>',
                    b'<root>\x00</root>', b'<root>', b'<r>' * 41 + b'</r>' * 41):
            with self.subTest(raw=raw[:20]), self.assertRaises((ValueError, SyntaxError)):
                inspect_schema(raw)
        with patch("ptitesondes_bnf_ccfr_schema_probe.MAX_NODES", 2):
            with self.assertRaises(ValueError):
                inspect_schema(b'<r><a/><b/></r>')

    def test_fixed_url_and_bounded_response(self):
        class Response(BytesIO):
            status = 200
            def geturl(self):
                return URL
        def read(req, timeout):
            self.assertEqual(req.full_url, URL)
            self.assertEqual(timeout, 60)
            return Response(b'<root/>')
        self.assertEqual(fetch_export(read), b'<root/>')
        with patch("ptitesondes_bnf_ccfr_schema_probe.MAX_BYTES", 3):
            with self.assertRaises(ValueError):
                fetch_export(read)

    def test_exact_library_comparison_is_only_a_hint(self):
        from ptitesondes_bnf_ccfr_schema_probe import library_index, compare_cultural
        xml = b"""<INSTITUTIONS><INSTITUTION><XML_FIELD><DID_SEL>
        <CODERCR>012345678</CODERCR><NOMETABLISSEMENT>Bibliotheque des jeux</NOMETABLISSEMENT>
        <NOMCOURT1>Ludotheque</NOMCOURT1></DID_SEL><ADRESSES_SEL><ADRESSE_SET>
        <ADRES_COMMUNE>Les Bois</ADRES_COMMUNE><ADRES_CODEPOSTAL>01230</ADRES_CODEPOSTAL>
        <ADRES_PAYS>France</ADRES_PAYS><ADRES_NOMRUE>Rue des jeux</ADRES_NOMRUE>
        <ADRES_LATITUDE>45.0</ADRES_LATITUDE><ADRES_LONGITUDE>3.0</ADRES_LONGITUDE>
        </ADRESSE_SET></ADRESSES_SEL></XML_FIELD></INSTITUTION></INSTITUTIONS>"""
        row = {"commune": "Les Bois", "nom_du_lieu": "Ludotheque", "code_commune": "01234",
               "code_postal": "01230", "numero_et_libelle_voie": "Rue des jeux",
               "adresse_complete": "Rue des jeux", "latitude": 45.0, "longitude": 3.0,
               "coordonnees_geographiques_lieu": "45.0,3.0",
               "coordonnees_geographiques_commune_lieu": "45.1,3.1"}
        index = library_index(xml)
        good = compare_cultural([row], index)
        self.assertEqual(good["counts"], {"point_and_street_concordant_hint": 1})
        self.assertEqual(good["numberless_counts"], good["counts"])
        self.assertFalse(good["publication_ready"])
        self.assertNotIn("Les Bois", str(good))
        self.assertEqual(compare_cultural([dict(row, numero_et_libelle_voie="Autre rue")], index)["counts"],
                         {"point_concordant_address_unconfirmed": 1})
        self.assertEqual(compare_cultural([dict(row, code_postal="99999")], index)["counts"],
                         {"no_exact_library": 1})
        self.assertEqual(compare_cultural([row], library_index(xml.replace(b"45.0", b"45.1")))["counts"],
                         {"point_conflict": 1})
        duplicate = xml.replace(b"</INSTITUTIONS>", xml.split(b"<INSTITUTIONS>")[1].split(b"</INSTITUTIONS>")[0]+b"</INSTITUTIONS>")
        self.assertEqual(compare_cultural([row], library_index(duplicate))["counts"], {"ambiguous_library": 1})

    def test_national_exact_join_counts_rcr_once_and_rejects_ambiguity(self):
        from ptitesondes_bnf_ccfr_schema_probe import compare_acceslibre
        hit = ("012345678", "rue des jeux", (45., 3.))
        index = {("les bois", "01230", name): [hit] for name in ("ludotheque", "bibliotheque")}
        row = {"id": "1", "name": "Ludotheque", "commune": "Les Bois",
               "code_insee": "01234", "postal_code": "01230", "numero": "",
               "voie": "Rue des jeux", "latitude": "45", "longitude": "3", "site_internet": ""}
        rows = [row, dict(row, id="2", name="Bibliotheque")]
        good = compare_acceslibre(index, rows)
        self.assertEqual(good["matched_rcrs"], 1)
        self.assertEqual(good["counts"], {"point_and_street_concordant_hint": 1})
        self.assertFalse(good["publication_ready"])
        self.assertEqual(compare_acceslibre(index, [row, dict(row, id="2")])["counts"],
                         {"acceslibre_ambiguous_or_invalid": 1})
        self.assertEqual(compare_acceslibre(index, [row, dict(row, id="2", name="Bibliotheque", latitude="46")])["counts"],
                         {"alias_outcome_conflict": 1})
        self.assertEqual(compare_acceslibre(index, [dict(row, postal_code="99999")])["matched_rcrs"], 0)

    def test_concordant_library_review_requires_admin_and_unique_alias(self):
        from ptitesondes_bnf_ccfr_schema_probe import compare_acceslibre, inspect_concordant_library
        record = ("012345678", "rue des jeux", (45., 3.))
        index = {("les bois", "01230", name): [record] for name in ("ludotheque", "bibliotheque")}
        row = {"id": "1", "name": "Ludotheque", "commune": "Les Bois",
               "code_insee": "01234", "postal_code": "01230", "numero": "",
               "voie": "Rue des jeux", "latitude": "45", "longitude": "3", "site_internet": ""}
        calls = []
        def inspect(hit, loc, street):
            calls.append(hit)
            return {"checked": 1}
        self.assertEqual(compare_acceslibre(index, [row], inspect=inspect)["official_counts"], {"checked": 1})
        self.assertEqual(compare_acceslibre(index, [row, dict(row, id="2", name="Bibliotheque")], inspect=inspect)["official_counts"],
                         {"review_alias_identity_ambiguous": 1})
        hit = calls[0]
        doc = [{"nom": "Les Bois", "code": "01234", "codesPostaux": ["01230"],
                "codeDepartement": "01", "codeRegion": "84",
                "departement": {"nom": "Ain", "code": "01"},
                "region": {"nom": "Auvergne-Rhone-Alpes", "code": "84"}}]
        def municipal(lead, *, hit):
            self.assertEqual(lead["code_commune"], "01234")
            return {"municipal_page_content_concordant_unverified": 1}
        self.assertEqual(inspect_concordant_library(hit, (45., 3.), "rue des jeux",
            admin_fetch=lambda *_: doc, municipal_inspect=municipal),
            {"review_admin_concordant": 1, "municipal_page_content_concordant_unverified": 1})
        self.assertEqual(inspect_concordant_library(hit, (45., 3.), "rue des jeux",
            admin_fetch=lambda *_: [], municipal_inspect=lambda *_: self.fail("unexpected page")),
            {"review_admin_unconfirmed": 1})

    def test_bnf_metadata_is_hint_only_and_duplicate_rcr_rejected(self):
        from ptitesondes_bnf_ccfr_schema_probe import library_metadata
        record = b"""<INSTITUTION><XML_FIELD><DID_SEL><CODERCR>012345678</CODERCR></DID_SEL>
        <CONTACT_SEL><ACCESWEB>https://ville.example.org/bibliotheque</ACCESWEB></CONTACT_SEL>
        <SERVICES_SEL><SERVICE_SET><SERVICE_SPECIF>Espace jeunesse</SERVICE_SPECIF></SERVICE_SET></SERVICES_SEL>
        <ACCES_SEL><CONDITIONACCES>Acces libre et gratuit</CONDITIONACCES></ACCES_SEL>
        </XML_FIELD></INSTITUTION>"""
        def document(value):
            return b"<INSTITUTIONS>" + value + b"</INSTITUTIONS>"
        result = library_metadata(document(record))["012345678"]
        self.assertEqual(result, {"websites": ["https://ville.example.org/bibliotheque"],
                                  "youth_hint": True, "public_hint": True, "restricted_hint": False})
        self.assertIsNone(library_metadata(document(record + record))["012345678"])
        restricted = library_metadata(document(record.replace(b"Acces libre et gratuit", b"Acces reserve")))["012345678"]
        self.assertFalse(restricted["youth_hint"])
        self.assertTrue(restricted["restricted_hint"])

    def test_review_offset_selects_disjoint_bounded_lots(self):
        from ptitesondes_bnf_ccfr_schema_probe import compare_acceslibre
        index, rows = {}, []
        for i in range(9):
            name = "bibliotheque " + str(i)
            index[("les bois", "01230", name)] = [(str(i).zfill(9), "rue des jeux", (45., 3.))]
            rows.append({"id": str(i), "name": name, "commune": "Les Bois",
                         "code_insee": "01234", "postal_code": "01230", "numero": "",
                         "voie": "Rue des jeux", "latitude": "45", "longitude": "3", "site_internet": ""})
        calls = []
        def inspect(hit, *_):
            calls.append(hit["erp_id"])
            return {"checked": 1}
        first = compare_acceslibre(index, rows, inspect=inspect)
        second = compare_acceslibre(index, rows, inspect=inspect, review_offset=4)
        self.assertEqual(calls, list(map(str, range(8))))
        self.assertEqual(first["review_eligible"], 9)
        self.assertEqual(second["official_inspected"], 4)
        self.assertEqual(second["review_offset"], 4)
        self.assertEqual(compare_acceslibre(index, rows, inspect=inspect, review_offset=8)["official_inspected"], 1)
        with self.assertRaises(ValueError):
            compare_acceslibre(index, rows, review_offset=-1)

    def test_directory_site_fallback_requires_two_matching_hosts(self):
        from ptitesondes_bnf_ccfr_schema_probe import inspect_concordant_library
        hit = {"name": "Bibliotheque", "city": "Les Bois", "postcode": "01230",
               "code_insee": "01234", "lat_hint": 45., "lng_hint": 3.,
               "website_hint": "https://bibliotheque.fr/"}
        doc = [{"nom": "Les Bois", "code": "01234", "codesPostaux": ["01230"],
                "codeDepartement": "01", "codeRegion": "84",
                "departement": {"nom": "Ain", "code": "01"},
                "region": {"nom": "Auvergne-Rhone-Alpes", "code": "84"}}]
        calls = []
        def check(lead, hit):
            calls.append(lead["site_internet_et_autres_liens"])
            return {"page_content_concordant_unverified": 1}
        kwargs = dict(admin_fetch=lambda *_: doc, municipal_inspect=lambda *a, **k: {},
                      directory_inspect=check)
        good = {"websites": ["https://bibliotheque.fr/jeunesse", "https://autre.fr/"]}
        result = inspect_concordant_library(hit, (45., 3.), "rue des jeux", metadata=good, **kwargs)
        self.assertEqual(result["bnf_dual_page_content_concordant_unverified"], 1)
        self.assertEqual(calls, [["https://bibliotheque.fr/jeunesse"]])
        result = inspect_concordant_library(hit, (45., 3.), "rue des jeux",
                     metadata={"websites": ["https://autre.fr/"]}, **kwargs)
        self.assertEqual(result["bnf_dual_directory_authority_unconfirmed"], 1)
        inspect_concordant_library(hit, (45., 3.), "rue des jeux",
                                   metadata=dict(good, restricted_hint=True), **kwargs)
        self.assertEqual(len(calls), 1)

    def test_ban_corroboration_never_uses_numberless_street_centroid(self):
        from ptitesondes_bnf_ccfr_schema_probe import corroborate_numbered_address
        hit = {"city": "Les Bois", "postcode": "01230", "code_insee": "01234",
               "number": "12", "street": "Rue des jeux", "lat_hint": 45., "lng_hint": 3.}
        def response(*_):
            return {"type": "FeatureCollection", "features": [{"type": "Feature",
                "geometry": {"type": "Point", "coordinates": [3., 45.]},
                "properties": {"type": "housenumber", "citycode": "01234", "postcode": "01230",
                               "city": "Les Bois", "housenumber": "12", "street": "Rue des jeux",
                               "label": "12 Rue des jeux 01230 Les Bois", "score": 0.99}}]}
        self.assertEqual(corroborate_numbered_address(hit, (45., 3.), "12 rue des jeux",
                                                     ban_fetch=response), "ban_third_point_concordant")
        self.assertEqual(corroborate_numbered_address(hit, (46., 3.), "12 rue des jeux",
                                                     ban_fetch=response), "ban_point_conflict")
        self.assertEqual(corroborate_numbered_address(hit, (45., 3.), "rue des jeux",
            ban_fetch=lambda *_: self.fail("street centroid forbidden")), "ban_numberless_not_applicable")
        self.assertEqual(corroborate_numbered_address(hit, (45., 3.), "13 rue des jeux",
            ban_fetch=lambda *_: self.fail("address conflict")), "ban_address_components_unconfirmed")

    def test_geo_audit_distinguishes_insee_conflict_and_missing_commune(self):
        from ptitesondes_bnf_ccfr_schema_probe import review_geography
        hit = {"city": "Les Bois", "postcode": "01230", "code_insee": "01234",
               "number": "", "street": "Rue des jeux", "lat_hint": 45., "lng_hint": 3.}
        doc = [{"nom": "Les Bois", "code": "01234", "codesPostaux": ["01230"],
                "codeDepartement": "01", "codeRegion": "84",
                "departement": {"nom": "Ain", "code": "01"},
                "region": {"nom": "Auvergne-Rhone-Alpes", "code": "84"}}]
        good = review_geography(hit, (45., 3.), "rue des jeux", admin_fetch=lambda *_: doc)
        self.assertEqual(good, {"bnf_admin_confirmed": 1, "acceslibre_admin_confirmed": 1,
                               "review_admin_concordant": 1, "ban_numberless_not_applicable": 1})
        answers = iter([[dict(doc[0], code="99999")], []])
        bad = review_geography(hit, (45., 3.), "rue des jeux", admin_fetch=lambda *_: next(answers),
                               ban_fetch=lambda *_: self.fail("admin conflict"))
        self.assertEqual(bad, {"bnf_admin_insee_mismatch": 1, "acceslibre_admin_no_commune": 1,
                              "review_admin_unconfirmed": 1})

    def test_triple_editorial_requires_fresh_geo_and_unrestricted_bnf_record(self):
        from ptitesondes_bnf_ccfr_schema_probe import review_triple_editorial
        hit = {"name": "Bibliotheque", "city": "Les Bois", "postcode": "01230", "code_insee": "01234"}
        meta = {"websites": ["https://bibliotheque.fr/jeunesse"]}
        calls = []
        def inspect(lead, hit):
            calls.append(lead)
            return {"page_content_concordant_unverified": 1}
        geo = lambda *a, **k: {"ban_third_point_concordant": 1}
        kw = dict(metadata=meta, geo_review=geo, official_inspect=inspect)
        self.assertEqual(review_triple_editorial(hit, (45., 3.), "12 rue des jeux", **kw)
                         ["triple_editorial_complete_research_hint"], 1)
        self.assertEqual(len(calls), 1)
        review_triple_editorial(hit, (45., 3.), "12 rue des jeux",
            **dict(kw, geo_review=lambda *a, **k: {"ban_point_conflict": 1}))
        review_triple_editorial(hit, (45., 3.), "12 rue des jeux",
            **dict(kw, metadata=dict(meta, restricted_hint=True)))
        self.assertEqual(len(calls), 1)
        self.assertNotIn("triple_editorial_complete_research_hint",
            review_triple_editorial(hit, (45., 3.), "12 rue des jeux",
                **dict(kw, official_inspect=lambda *a: {"page_content_concordant_unverified": 1,
                                                        "page_access_restricted": 1})))

    def test_cli_triple_editorial_runs_actual_comparison_entrypoint(self):
        import io
        import json
        from contextlib import redirect_stdout
        from unittest.mock import patch
        import ptitesondes_bnf_ccfr_schema_probe as probe
        raw = b"<INSTITUTIONS/>"
        output = io.StringIO()
        with patch.object(probe, "fetch_export", return_value=raw), \
             patch.object(probe, "live_acceslibre", return_value={"checked": 1}) as live, \
             redirect_stdout(output):
            probe.main(["--review-offset", "0", "--triple-editorial"])
        live.assert_called_once_with({}, {}, review_offset=0, geo_only=False, triple_editorial=True)
        result = json.loads(output.getvalue().splitlines()[-1])
        self.assertEqual(result["samples"], [])
        self.assertEqual(result["acceslibre"], {"checked": 1})
        self.assertFalse(result["publication_ready"])
        self.assertEqual(result["public_writes"], 0)

    def test_youth_directory_review_does_not_require_acceslibre_and_preserves_ambiguity(self):
        from ptitesondes_bnf_ccfr_schema_probe import youth_directory_review
        index = {
            ("les bois", "01230", "bibliotheque jeunesse"): [("000000001", "12 rue des jeux", (45., 3.))],
            ("les bois", "01230", "bibliotheque municipale"): [("000000002", "rue des jeux", (45., 3.))],
            ("les bois", "01230", "mediatheque jeunesse"): [("000000003", "14 rue des jeux", (45., 3.))],
            ("les bois", "01230", "bibliotheque"): [("000000004", "16 rue des jeux", (45., 3.))],
        }
        metadata = {rcr: {"websites": ["https://bibliotheque.fr/"], "youth_hint": rcr == "000000002",
                          "restricted_hint": rcr == "000000003"} for rcr in
                    ("000000001", "000000002", "000000003", "000000004")}
        calls = []
        def inspect(lead, loc):
            calls.append(lead["nom_du_lieu"])
            return {"checked": 1}
        result = youth_directory_review(index, metadata, inspect=inspect)
        self.assertEqual(calls, ["bibliotheque jeunesse"])
        self.assertEqual(result["eligible"], 1)
        self.assertEqual(result["counts"]["numberless_separate_route_required"], 1)
        self.assertFalse(result["publication_ready"])
        self.assertEqual(result["public_writes"], 0)
        index[("les bois", "01230", "alias")] = [index[("les bois", "01230", "bibliotheque jeunesse")][0], None]
        self.assertEqual(youth_directory_review(index, metadata)["eligible"], 0)

    def test_youth_review_falls_back_to_municipal_authority_after_ban(self):
        from ptitesondes_bnf_ccfr_schema_probe import inspect_youth_directory
        lead = {"nom_du_lieu": "bibliotheque jeunesse", "commune": "les bois",
                "code_postal": "01230", "numero_et_libelle_voie": "12 rue des jeux",
                "adresse_complete": "12 rue des jeux",
                "site_internet_et_autres_liens": ["https://bibliotheque.fr/"]}
        doc = [{"nom": "Les Bois", "code": "01234", "codesPostaux": ["01230"],
                "codeDepartement": "01", "codeRegion": "84",
                "departement": {"nom": "Ain", "code": "01"},
                "region": {"nom": "Auvergne-Rhone-Alpes", "code": "84"}}]
        response = {"type": "FeatureCollection", "features": [{"type": "Feature",
            "geometry": {"type": "Point", "coordinates": [3., 45.]},
            "properties": {"type": "housenumber", "citycode": "01234", "postcode": "01230",
                           "city": "Les Bois", "housenumber": "12", "street": "Rue des jeux",
                           "label": "12 Rue des jeux 01230 Les Bois", "score": 0.99}}]}
        called = []
        def municipal(lead, *, hit):
            called.append(lead["code_commune"])
            return {"municipal_page_content_concordant_unverified": 1}
        kwargs = dict(admin_fetch=lambda *_: doc, ban_fetch=lambda *_: response,
                      municipal_inspect=municipal)
        result = inspect_youth_directory(lead, (45., 3.),
                     official_inspect=lambda *_: {"page_unavailable": 1}, **kwargs)
        self.assertEqual(called, ["01234"])
        self.assertEqual(result["youth_municipal_municipal_page_content_concordant_unverified"], 1)
        inspect_youth_directory(lead, (45., 3.),
                     official_inspect=lambda *_: {"page_access_restricted": 1}, **kwargs)
        self.assertEqual(len(called), 1)
        inspect_youth_directory(lead, (46., 3.),
                     official_inspect=lambda *_: self.fail("conflicting coordinates"), **kwargs)
        self.assertEqual(len(called), 1)
        missing_site = dict(lead, site_internet_et_autres_liens=[])
        result = inspect_youth_directory(missing_site, (45., 3.),
                     official_inspect=lambda *_: self.fail("no directory website"), **kwargs)
        self.assertEqual(result["youth_editorial_website_missing"], 1)
        self.assertEqual(result["youth_municipal_municipal_page_content_concordant_unverified"], 1)
        self.assertEqual(len(called), 2)
        result = inspect_youth_directory(missing_site, (45., 3.),
                     **dict(kwargs, admin_fetch=lambda *_: []))
        self.assertEqual(result, {"youth_admin_unconfirmed": 1, "youth_admin_no_commune": 1})
        self.assertEqual(len(called), 2)

    def test_missing_website_does_not_block_municipal_discovery(self):
        from ptitesondes_bnf_ccfr_schema_probe import youth_directory_review
        index = {
            ("les bois", "01230", "bibliotheque jeunesse"): [("000000001", "12 rue des jeux", (45., 3.))],
            ("les bois", "01230", "mediatheque jeunesse"): [("000000002", "14 rue des jeux", (45., 3.))],
        }
        metadata = {
            "000000001": {"websites": [], "restricted_hint": False},
            "000000002": {"websites": [], "restricted_hint": True},
        }
        calls = []
        result = youth_directory_review(index, metadata, inspect=lambda lead, loc: calls.append(lead) or {})
        self.assertEqual(result["eligible"], 1)
        self.assertEqual(result["counts"]["website_missing_municipal_route"], 1)
        self.assertEqual(calls[0]["site_internet_et_autres_liens"], [])
        self.assertFalse(result["publication_ready"])
        self.assertEqual(result["public_writes"], 0)

    def test_numberless_youth_lots_are_separate_and_read_only(self):
        from ptitesondes_bnf_ccfr_schema_probe import youth_directory_review
        index = {
            ("les bois", "01230", "bibliotheque jeunesse"): [("000000001", "rue des jeux", (45., 3.))],
            ("les bois", "01230", "mediatheque jeunesse"): [("000000002", "14 rue des jeux", (45., 3.))],
            ("les bois", "01230", "ludotheque"): [("000000003", "place des jeux", (45., 3.))],
        }
        meta = {rcr: {"websites": [], "youth_hint": True, "restricted_hint": False}
                for rcr in ("000000001", "000000002", "000000003")}
        calls = []
        result = youth_directory_review(index, meta, numberless=True,
                     inspect=lambda lead, loc: calls.append(lead["numero_et_libelle_voie"]) or {})
        self.assertEqual(calls, ["rue des jeux", "place des jeux"])
        self.assertEqual(result["eligible"], 2)
        self.assertEqual(result["inspected"], 2)
        self.assertFalse(result["publication_ready"])
        self.assertEqual(result["public_writes"], 0)
        self.assertEqual(youth_directory_review(index, meta)["eligible"], 1)

    def test_numberless_editorial_never_approves_coordinates(self):
        from ptitesondes_bnf_ccfr_schema_probe import inspect_numberless_youth
        lead = {"nom_du_lieu": "bibliotheque jeunesse", "commune": "les bois",
                "code_postal": "01230", "numero_et_libelle_voie": "rue des jeux",
                "adresse_complete": "rue des jeux", "site_internet_et_autres_liens": []}
        doc = [{"nom": "Les Bois", "code": "01234", "codesPostaux": ["01230"],
                "codeDepartement": "01", "codeRegion": "84",
                "departement": {"nom": "Ain", "code": "01"},
                "region": {"nom": "Auvergne-Rhone-Alpes", "code": "84"}}]
        calls = []
        def municipal(bound, *, hit):
            calls.append(hit["number"])
            return {"municipal_page_content_concordant_unverified": 1}
        kw = dict(admin_fetch=lambda *_: doc, municipal_inspect=municipal,
                  official_inspect=lambda *_: self.fail("no listed site"))
        result = inspect_numberless_youth(lead, (45., 3.), **kw)
        self.assertEqual(result, {"numberless_admin_concordant": 1,
                                  "numberless_editorial_website_missing": 1,
                                  "numberless_municipal_municipal_page_content_concordant_unverified": 1})
        self.assertEqual(calls, [""])
        self.assertEqual(inspect_numberless_youth(dict(lead, numero_et_libelle_voie="12 rue des jeux"),
                         (45., 3.), **kw), {"numberless_address_invalid": 1})
        self.assertEqual(inspect_numberless_youth(lead, (45., 3.),
                         **dict(kw, admin_fetch=lambda *_: [])), {"numberless_admin_unconfirmed": 1})
        self.assertEqual(calls, [""])

    def test_postcode_research_requires_same_commune_and_unique_exact_ban(self):
        from ptitesondes_bnf_ccfr_schema_probe import research_postcode_conflict, inspect_youth_directory
        lead = {"nom_du_lieu": "bibliotheque jeunesse", "commune": "les bois",
                "code_postal": "01239", "numero_et_libelle_voie": "12 rue des jeux",
                "adresse_complete": "12 rue des jeux", "site_internet_et_autres_liens": []}
        doc = [{"nom": "Les Bois", "code": "01234", "codesPostaux": ["01230", "01231"],
                "codeDepartement": "01", "codeRegion": "84",
                "departement": {"nom": "Ain", "code": "01"},
                "region": {"nom": "Auvergne-Rhone-Alpes", "code": "84"}}]
        calls = []
        def response(facts):
            postcode = facts["postcode"]
            calls.append(postcode)
            features = []
            if postcode == "01230":
                features = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [3., 45.]},
                             "properties": {"type": "housenumber", "citycode": "01234",
                                            "postcode": postcode, "city": "Les Bois",
                                            "housenumber": "12", "street": "Rue des jeux",
                                            "label": "12 Rue des jeux 01230 Les Bois", "score": 0.99}}]
            return {"type": "FeatureCollection", "features": features}
        result = inspect_youth_directory(lead, (45., 3.), admin_fetch=lambda *_: doc,
                    ban_fetch=response, official_inspect=lambda *_: self.fail("unresolved postcode"),
                    municipal_inspect=lambda *_: self.fail("unresolved postcode"))
        self.assertEqual(calls, ["01230", "01231"])
        self.assertEqual(result["postcode_research_unique_address_hint"], 1)
        self.assertEqual(result["youth_admin_postcode_mismatch"], 1)
        self.assertNotIn("youth_bnf_ban_concordant", result)
        self.assertEqual(lead["code_postal"], "01239")
        self.assertEqual(research_postcode_conflict(lead, (45., 3.), [dict(doc[0], nom="Autre commune")],
                         ban_fetch=lambda *_: self.fail("different commune")),
                         {"postcode_research_commune_unconfirmed": 1})
        def unavailable(facts):
            if facts["postcode"] == "01231":
                raise OSError("test")
            return response(facts)
        result = research_postcode_conflict(lead, (45., 3.), doc, ban_fetch=unavailable)
        self.assertNotIn("postcode_research_unique_address_hint", result)
        self.assertEqual(result["postcode_research_ban_unavailable"], 1)
        checked = []
        def municipal(bound, *, hit):
            checked.append((bound["code_postal"], hit["postcode"], bound["code_commune"]))
            return {"municipal_page_content_concordant_unverified": 1}
        result = inspect_youth_directory(lead, (45., 3.), admin_fetch=lambda *_: doc,
                    ban_fetch=response, postcode_editorial=True,
                    official_inspect=lambda *_: self.fail("no listed website"),
                    municipal_inspect=municipal)
        self.assertEqual(checked, [("01230", "01230", "01234")])
        self.assertEqual(result["postcode_research_editorial_attempted"], 1)
        self.assertEqual(result["postcode_research_editorial_municipal_municipal_page_content_concordant_unverified"], 1)
        self.assertNotIn("youth_bnf_ban_concordant", result)
        self.assertEqual(lead["code_postal"], "01239")
        result = inspect_youth_directory(lead, (45., 3.), admin_fetch=lambda *_: doc,
                    ban_fetch=unavailable, postcode_editorial=True,
                    municipal_inspect=lambda *_: self.fail("incomplete postcode research"))
        self.assertNotIn("postcode_research_editorial_attempted", result)

    def test_service_urls_only_from_explicit_unrestricted_youth_service(self):
        from ptitesondes_bnf_ccfr_schema_probe import library_metadata, youth_directory_review
        raw = b"""<INSTITUTIONS><INSTITUTION><XML_FIELD><DID_SEL><CODERCR>012345678</CODERCR></DID_SEL>
        <CONTACT_SEL><ACCESWEB>https://ville.example.org/bibliotheque</ACCESWEB></CONTACT_SEL>
        <SERVICES_SEL>
        <SERVICE_SET><SERVICE_SPECIF>Espace jeunesse</SERVICE_SPECIF>
        <SERVICE_URL>https://ville.example.org/jeunesse</SERVICE_URL></SERVICE_SET>
        <SERVICE_SET><SERVICE_SPECIF>Catalogue</SERVICE_SPECIF>
        <SERVICE_URL>https://ville.example.org/catalogue</SERVICE_URL></SERVICE_SET>
        </SERVICES_SEL></XML_FIELD></INSTITUTION></INSTITUTIONS>"""
        meta = library_metadata(raw)
        self.assertEqual(meta["012345678"]["youth_service_websites"], ["https://ville.example.org/jeunesse"])
        index = {("les bois", "01230", "bibliotheque jeunesse"): [("012345678", "12 rue des jeux", (45., 3.))]}
        calls = []
        result = youth_directory_review(index, meta, inspect=lambda lead, loc: calls.append(lead) or {})
        self.assertEqual(calls[0]["site_internet_et_autres_liens"],
                         ["https://ville.example.org/jeunesse", "https://ville.example.org/bibliotheque"])
        self.assertEqual(result["counts"]["youth_service_website_route"], 1)
        self.assertFalse(result["publication_ready"])
        self.assertEqual(result["public_writes"], 0)
        restricted = library_metadata(raw.replace(b"Espace jeunesse", b"Espace jeunesse acces reserve"))
        self.assertNotIn("youth_service_websites", restricted["012345678"])
        self.assertEqual(youth_directory_review(index, restricted)["eligible"], 0)
        meta["012345678"]["youth_service_websites"] = ["https://ville.example.org/" + str(i) for i in range(5)]
        calls.clear()
        result = youth_directory_review(index, meta, inspect=lambda lead, loc: calls.append(lead) or {})
        self.assertEqual(result["counts"]["youth_service_website_budget_exceeded"], 1)
        self.assertEqual(calls[0]["site_internet_et_autres_liens"], ["https://ville.example.org/bibliotheque"])
