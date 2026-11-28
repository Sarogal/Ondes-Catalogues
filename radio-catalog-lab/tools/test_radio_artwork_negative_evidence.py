import unittest

from radio_artwork_negative_evidence import reject_reason, social_link, social_icon_url, confirmed_logo_removals
from radio_daily_missing_logo import candidates

BAD = "d41bb7131896dcdf6a8bb1119465778fd488a71abb8cdb8b38b7839439585a22"
HOME = "https://radio.example.org/"
STATION = {"display_name": "Bollocks Rock & Metal Radio", "homepage": HOME,
           "streams": [{"url": "https://radio.example.org/live.mp3"}]}


class ArtworkNegativeEvidenceTests(unittest.TestCase):
    def test_confirmed_digest_regardless_of_filename(self):
        self.assertIsNotNone(reject_reason(BAD, HOME + "bollocksradio.png"))
        self.assertIsNone(reject_reason("a" * 64, HOME + "bollocksradio.png"))

    def test_removal_plan_does_not_mutate_catalog_or_remove_station(self):
        doc = {"stations": [
            {"go_station_id": "one", "logo": {"sha256": BAD}, "streams": ["unchanged"]},
            {"go_station_id": "two", "logo": {"sha256": "a" * 64}},
            {"go_station_id": "three", "logo": None},
        ]}
        plan = confirmed_logo_removals(doc)
        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0]["station_id"], "one")
        self.assertEqual(plan[0]["expected_logo_sha256"], BAD)
        self.assertIsNone(plan[0]["replacement"])
        self.assertEqual(doc["stations"][0]["logo"]["sha256"], BAD)
        self.assertEqual(doc["stations"][0]["streams"], ["unchanged"])
        self.assertEqual(len(doc["stations"]), 3)

    def test_social_link_checks_hostname_boundary(self):
        self.assertTrue(social_link("https://www.instagram.com/bollocksradio/"))
        self.assertFalse(social_link("https://instagram.com.example.org/"))
        self.assertFalse(social_link("https://radio.example.org/?next=instagram.com"))

    def test_generic_platform_icon_filename(self):
        self.assertTrue(social_icon_url(HOME + "social-instagram-icon.png"))
        self.assertTrue(social_icon_url(HOME + "Facebook.png"))
        self.assertFalse(social_icon_url(HOME + "radio-instagram-session.png"))

    def test_misleading_social_alt_blocks_og_fallback(self):
        html = b"""<html><head><title>Bollocks Rock &amp; Metal Radio</title>
        <meta property="og:title" content="Bollocks Rock &amp; Metal Radio">
        <meta property="og:image" content="/bollocksradio.png"></head>
        <body><a href="https://www.instagram.com/bollocksradio/">
        <img src="/bollocksradio.png" alt="Bollocks Rock &amp; Metal Radio logo">
        </a></body></html>"""
        self.assertEqual(candidates(STATION, HOME, html), {})

    def test_unrelated_official_image_not_blocked(self):
        html = b"""<html><head><title>Bollocks Rock &amp; Metal Radio</title>
        <meta property="og:title" content="Bollocks Rock &amp; Metal Radio">
        <meta property="og:image" content="/station.png"></head>
        <body><a href="https://www.instagram.com/bollocksradio/">
        <img src="/bollocksradio.png" alt="Bollocks Rock &amp; Metal Radio logo">
        </a></body></html>"""
        self.assertEqual(candidates(STATION, HOME, html),
                         {HOME + "station.png": "named_page_og_image"})


if __name__ == "__main__":
    unittest.main()
