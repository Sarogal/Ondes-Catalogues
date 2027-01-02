"""Synthetic source fixtures: no network requests or credentials."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ptitesondes_datatourisme_family_place_discovery import (
    FLAGS, PAGE_SIZE, MAX_PAGES, MAX_BYTES, fetch_page, request_url,
    parse_poi, parse_page, scan,
)


def poi(i=1):
    return {"uuid": "00000000-0000-4000-8000-%012d" % i,
            "label": {"fr": "Ferme des chèvres %d" % i},
            "type": ["PlaceOfInterest", "TeachingFarm"], "isObsolete": False,
            "lastUpdate": "2026-12-28",
            "hasBeenCreatedBy": [{"legalName": "Office de tourisme fictif"}],
            "isLocatedAt": [{"address": [{"addressLocality": "Les Bois",
                           "postalCode": "01234", "hasAddressCity": {"insee": "01001"}}]}]}


def page(n, total):
    start = (n - 1) * PAGE_SIZE
    return {"objects": [poi(i + 1) for i in range(start, min(start + PAGE_SIZE, total))],
            "meta": {"page": n, "page_size": PAGE_SIZE, "total": total,
                     "total_pages": (total + PAGE_SIZE - 1) // PAGE_SIZE,
                     "next": "https://untrusted.invalid/?api_key=ignored"}}


class TeachingFarmDiscoveryTests(unittest.TestCase):
    def test_explicit_type_and_attribution_are_private_hints(self):
        item = parse_poi(poi())
        self.assertEqual(item["kind"], "permanent_place")
        self.assertEqual(item["name_hint"], "Ferme des chèvres 1")
        self.assertEqual(item["category_hint_only"], "ferme-pedagogique")
        self.assertEqual(item["source_creator_names"], ["Office de tourisme fictif"])
        self.assertEqual(item["source_last_update"], "2026-12-28")
        self.assertEqual(item["insee_hint"], "01001")
        self.assertTrue(all(item[k] == v for k, v in FLAGS.items()))
        self.assertNotIn("lat", item)
        self.assertNotIn("date_start", item)
        self.assertNotIn("sessions", item)

    def test_regular_farm_or_event_not_admitted_as_permanent_candidate(self):
        for kind in ("Farm", "FarmhouseInn", "EntertainmentAndEvent"):
            row = dict(poi(), type=[kind])
            with self.assertRaises(ValueError):
                parse_poi(row)

    def test_obsolete_and_missing_attribution_preserved_without_approval(self):
        row = dict(poi(), isObsolete=True, hasBeenCreatedBy=[], lastUpdate=None)
        item = parse_poi(row)
        self.assertTrue(item["source_obsolete"])
        self.assertEqual(item["source_creator_names"], [])
        self.assertIsNone(item["source_last_update"])
        self.assertFalse(item["publication_ready"])

    def test_conflicting_addresses_never_guess_city(self):
        row = poi()
        alternative = deepcopy(row["isLocatedAt"][0]["address"][0])
        alternative["addressLocality"] = "Autre commune"
        alternative["hasAddressCity"]["insee"] = "02001"
        row["isLocatedAt"][0]["address"].append(alternative)
        item = parse_poi(row)
        self.assertIsNone(item["city_hint"])
        self.assertIsNone(item["insee_hint"])
        self.assertFalse(item["gps_verified"])

    def test_pagination_resume_and_wrap(self):
        calls = []
        def fetch(n):
            calls.append(n)
            return page(n, 100)
        one = scan(fetch=fetch)
        self.assertEqual(calls, [1, 2, 3])
        self.assertEqual(len(one["records"]), 60)
        self.assertEqual(one["next_page"], 4)
        two = scan(one["next_page"], fetch=fetch)
        self.assertEqual(calls, [1, 2, 3, 4, 5])
        self.assertEqual(two["next_page"], 1)
        self.assertEqual(len(two["records"]), 40)

    def test_empty_and_incomplete_pages(self):
        self.assertEqual(scan(fetch=lambda n: page(n, 0))["next_page"], 1)
        broken = page(1, 40)
        broken["objects"].pop()
        with self.assertRaises(ValueError):
            scan(fetch=lambda n: broken)

    def test_changed_total_and_duplicate_never_advance(self):
        with self.assertRaises(ValueError):
            scan(fetch=lambda n: page(n, 60 if n == 1 else 61))
        def duplicate(n):
            doc = page(n, 60)
            if n == 2:
                doc["objects"][0] = poi(1)
            return doc
        with self.assertRaises(ValueError):
            scan(fetch=duplicate)

    def test_order_and_timestamp_validation(self):
        swapped = page(1, 5)
        swapped["objects"].reverse()
        with self.assertRaises(ValueError):
            parse_page(swapped, 1)
        item = parse_poi(dict(poi(), lastUpdate="2026-12-28T15:00:00Z"))
        self.assertEqual(item["source_last_update"], "2026-12-28")
        self.assertIsNone(parse_poi(dict(poi(), lastUpdate="2026-02-31"))["source_last_update"])

    def test_bounded_pages_and_time(self):
        calls = []
        def fetch(n):
            calls.append(n)
            return page(n, 100)
        with self.assertRaises(ValueError):
            scan(fetch=fetch, budget=MAX_PAGES + 1)
        times = iter([0, 31])
        self.assertEqual(scan(fetch=fetch, clock=lambda: next(times))["next_page"], 2)
        self.assertEqual(calls, [1])
        with self.assertRaises(ValueError):
            parse_page({"meta": {"total": 10001}, "objects": []}, 1)

    def test_shrink_requires_valid_first_page_and_counts_probe(self):
        calls = []
        def fetch(n):
            calls.append(n)
            return page(n, 21)
        result = scan(4, fetch=fetch, budget=3)
        self.assertEqual(calls, [4, 1, 2])
        self.assertTrue(result["recovered_from_shrink"])
        self.assertEqual(result["requested_start_page"], 4)
        self.assertEqual(result["start_page"], 1)
        self.assertEqual(result["requests_used"], 3)
        self.assertEqual(result["pages_examined"], 2)
        self.assertEqual(result["next_page"], 1)

    def test_transient_error_does_not_reset_valid_cursor(self):
        calls = []
        def fetch(n):
            calls.append(n)
            if n == 3:
                raise OSError("transient")
            return page(n, 80)
        with self.assertRaisesRegex(ValueError, "cursor_page_still_exists"):
            scan(3, fetch=fetch, budget=3)
        self.assertEqual(calls, [3, 1])

    def test_recovery_never_exceeds_budget_or_resets_after_partial_batch(self):
        calls = []
        def fetch(n):
            calls.append(n)
            if n == 3:
                raise OSError("unavailable")
            return page(n, 80)
        with self.assertRaises(OSError):
            scan(3, fetch=fetch, budget=1)
        self.assertEqual(calls, [3])
        calls.clear()
        with self.assertRaises(OSError):
            scan(2, fetch=fetch, budget=3)
        self.assertEqual(calls, [2, 3])

    def test_fixed_endpoint_header_no_network_and_no_return_of_secret(self):
        self.assertIn("TeachingFarm", request_url(1))
        self.assertNotIn("api_key", request_url(1))
        with patch("ptitesondes_datatourisme_family_place_discovery.build_opener") as opener:
            response = MagicMock()
            response.read.return_value = b'{"ok": true}'
            opener.return_value.open.return_value.__enter__.return_value = response
            self.assertEqual(fetch_page(1, "test-secret"), {"ok": True})
            req = opener.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url, request_url(1))
            self.assertEqual(req.get_header("X-api-key"), "test-secret")
            response.read.assert_called_once_with(MAX_BYTES + 1)
            response.read.return_value = b"x" * (MAX_BYTES + 1)
            with self.assertRaisesRegex(ValueError, "^datatourisme_source_unavailable$"):
                fetch_page(1, "test-secret")


if __name__ == "__main__":
    unittest.main()
