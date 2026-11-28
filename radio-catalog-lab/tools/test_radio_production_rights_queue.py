import unittest
from unittest.mock import patch
from radio_production_rights_queue import review,MYTUNER_TERMS,BOB_TERMS,under

class ProductionRightsQueueTests(unittest.TestCase):
    def test_shared_digest_not_multiple_permission_grants(self):
        rows=[{"station_id":"a","prior_url":"https://mytuner.global.ssl.fastly.net/logo.png","action":"legacy_external_recheck"},
              {"station_id":"b","prior_url":"https://mytuner.global.ssl.fastly.net/logo.png","action":"legacy_external_recheck"},
              {"station_id":"c","prior_url":"https://raw.githubusercontent.com/Sarogal/Ondes-Catalogues/old/logo.png","action":"historical_mirror_rediscover"}]
        doc={"stations":[{"go_station_id":"a","logo":{"sha256":"1"*64},"homepage":"https://radcap.ru/a"},
                         {"go_station_id":"b","logo":{"sha256":"1"*64},"homepage":"https://radcap.ru/b"},
                         {"go_station_id":"c","logo":{"sha256":"2"*64},"homepage":"https://www.radiobob.de/"},
                         {"go_station_id":"d","logo":None,"homepage":None}]}
        with patch("radio_production_rights_queue.inventory",return_value={"records":rows}):
            r=review({},doc)
        self.assertEqual((r["distinct_logos"],r["references"],r["authorized_distinct"]),(2,3,0))
        self.assertEqual(r["groups"][0]["policy_evidence"],[MYTUNER_TERMS])
        self.assertEqual(r["groups"][1]["policy_evidence"],[BOB_TERMS])
        self.assertFalse(r["publication_allowed"])
        self.assertTrue(all(not g["rehosting_authorized"] for g in r["groups"]))
    def test_domain_boundary(self):
        self.assertTrue(under("images.radiobob.de","radiobob.de"))
        self.assertFalse(under("notradiobob.de","radiobob.de"))
