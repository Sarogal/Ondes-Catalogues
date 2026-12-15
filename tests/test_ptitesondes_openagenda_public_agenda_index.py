"""Offline security and pagination tests for national OpenAgenda index discovery."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ptitesondes_openagenda_public_agenda_index import (
    API, PAGE_SIZE, SCHEMA, STATE_SCHEMA, _validated_page,
    load_state, read_index_page, scan_index_pages,
    _write_new_report, _write_state_atomic, main,
)

KEY = "oa_pk_example_read_only_key_long_enough"


def row(uid, name=None, **extra):
    return {
        "uid": uid, "slug": f"agenda-{uid}",
        "title": name or f"Agenda de test {uid}",
        **extra,
    }


def page(uids, after=None):
    return {"agendas": [row(uid) for uid in uids], "after": after}


class Response:
    def __init__(self, request, document, *, status=200, redirect=None):
        self.status = status
        self.url = redirect or request.full_url
        self.raw = io.BytesIO(json.dumps(document).encode("utf-8"))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def geturl(self):
        return self.url

    def read(self, size=-1):
        return self.raw.read(size)


class NationalOpenAgendaIndexTests(unittest.TestCase):
    def test_documented_api_get_uses_private_key_header_and_after_array(self):
        request_urls = []
        def fetch(request, timeout):
            self.assertEqual(timeout, 20)
            self.assertTrue(request.has_header("Key"))
            self.assertEqual(request.get_header("Key"), KEY)
            self.assertNotIn(KEY, request.full_url)
            request_urls.append(request.full_url)
            return Response(request, page([102, 103], after=[1, 103]))
        got = read_index_page(KEY, [1, 101], size=2, opener=fetch)
        self.assertEqual(got["after"], [1, 103])
        self.assertEqual([x["uid"] for x in got["agendas"]], [102, 103])
        self.assertEqual(request_urls, [API + "?size=2&includeFields%5B%5D=uid&includeFields%5B%5D=slug"
                                 "&includeFields%5B%5D=title&after%5B%5D=1&after%5B%5D=101"])

    def test_public_api_index_does_not_depend_on_venue_or_genre_whitelist(self):
        asked = []
        def fetch(key, cursor, *, size):
            asked.append((cursor, size))
            if cursor is None:
                return page([1, 2, 3], after=[1, 3])
            return page([4, 5])
        result = scan_index_pages([2, 5], reader=fetch, pages=4)
        self.assertEqual(result["counts"]["pages_read"], 2)
        self.assertEqual(result["counts"]["configured_agenda_seen"], 2)
        self.assertEqual(result["counts"]["new_index_agendas_unverified"], 3)
        self.assertEqual([x["agenda_uid"] for x in result["new_agenda_candidates"]],
                         [1, 3, 4])
        self.assertTrue(result["index_pass_exhausted"])
        self.assertIsNone(result["next_cursor"])
        self.assertEqual(asked, [(None, PAGE_SIZE), ([1, 3], PAGE_SIZE)])
        self.assertFalse(result["publication_ready"])
        self.assertFalse(result["owner_independently_verified"])
        self.assertFalse(result["publisher_connected"])
        self.assertEqual(result["public_writes"], 0)

    def test_recently_added_events_sort_uses_its_own_explicit_api_order(self):
        urls = []
        def fetch(request, timeout):
            urls.append(request.full_url)
            return Response(request, page([554, 555], after=[1, 555]))
        result = read_index_page(KEY, None, size=2, opener=fetch,
                                 sort="recentlyAddedEvents.desc")
        self.assertEqual(result["after"], [1, 555])
        self.assertEqual(urls, [API +
            "?size=2&includeFields%5B%5D=uid&includeFields%5B%5D=slug"
            "&includeFields%5B%5D=title&sort=recentlyAddedEvents.desc"])
        with self.assertRaisesRegex(ValueError, "invalid_oa_index_request"):
            read_index_page(KEY, sort="createdAt.desc", opener=fetch)

    def test_geographic_search_is_pinned_and_never_reuses_relevance_cursor(self):
        urls = []
        def fetch(request, timeout):
            urls.append(request.full_url)
            return Response(request, page([123], after=[0.43, 123]))
        result = read_index_page(KEY, search="Île-de-France", opener=fetch)
        self.assertEqual([x["uid"] for x in result["agendas"]], [123])
        self.assertIsNone(result["after"])
        self.assertIn("search=%C3%8Ele-de-France", urls[0])
        self.assertNotIn("official=", urls[0])
        with self.assertRaisesRegex(ValueError, "invalid_oa_index_request"):
            read_index_page(KEY, [1, 123], search="Mayotte", opener=fetch)

    def test_recent_index_scan_preserves_unfiltered_source_fairness(self):
        def fresh(key, cursor, *, size, sort):
            self.assertEqual(sort, "recentlyAddedEvents.desc")
            self.assertIsNone(cursor)
            return page([987654, 445566], after=[1, 445566])
        result = scan_index_pages([], pages=1, reader=fresh,
                                  sort="recentlyAddedEvents.desc")
        self.assertEqual([x["agenda_uid"] for x in
                          result["new_agenda_candidates"]], [987654, 445566])
        with self.assertRaisesRegex(ValueError, "invalid_oa_index_scan"):
            scan_index_pages([], sort="unknown", reader=fresh)

    def test_pagination_can_resume_without_reusing_previous_page(self):
        def first(key, cursor, *, size):
            self.assertIsNone(cursor)
            return page([1, 2], after=[1, 2])
        one = scan_index_pages([], pages=1, reader=first)
        self.assertFalse(one["index_pass_exhausted"])
        self.assertEqual(one["next_cursor"], [1, 2])
        def later(key, cursor, *, size):
            self.assertEqual(cursor, [1, 2])
            return page([3])
        two = scan_index_pages([], pages=1, reader=later,
                               start_cursor=one["next_cursor"])
        self.assertTrue(two["index_pass_exhausted"])
        self.assertEqual([r["agenda_uid"] for r in two["new_agenda_candidates"]], [3])

    def test_api_self_declared_official_flag_never_certifies_source(self):
        result = scan_index_pages([], pages=1,
                                  reader=lambda key, cursor, size:
                                  {"agendas": [row(1, official=True)],
                                   "after": None})
        item = result["new_agenda_candidates"][0]
        self.assertFalse(item["owner_verified"])
        self.assertFalse(item["organiser_verified"])
        self.assertFalse(item["rights_reviewed"])
        self.assertFalse(item["publisher_enabled"])

    def test_live_invalid_identity_is_quarantined_not_a_page_failure(self):
        def fetch(request, timeout):
            return Response(request, {"agendas": [
                row(11), {**row(12), "slug": "INVALID"},
                {**row(13), "title": None}, row(14)], "after": [1, 14]})
        def reader(key, cursor, *, size):
            return read_index_page(key, cursor, size=size, opener=fetch)
        result = scan_index_pages([], pages=1, reader=reader, public_read_key=KEY)
        self.assertEqual(result["counts"]["held_identity_rows"], 2)
        self.assertEqual(result["next_cursor"], [1, 14])
        self.assertEqual([x["agenda_uid"] for x in result["new_agenda_candidates"]],
                         [11, 14])
        self.assertFalse(result["publication_ready"])
        self.assertEqual(result["public_writes"], 0)

    def test_live_all_invalid_page_advances_to_next_valid_page(self):
        pages = iter([
            {"agendas": [{**row(11), "slug": None}], "after": [1, 11]},
            {"agendas": [row(12)], "after": None},
        ])
        def fetch(request, timeout):
            return Response(request, next(pages))
        def reader(key, cursor, *, size):
            return read_index_page(key, cursor, size=size, opener=fetch)
        result = scan_index_pages([], pages=2, reader=reader, public_read_key=KEY)
        self.assertEqual(result["counts"]["held_identity_rows"], 1)
        self.assertEqual(result["counts"]["pages_read"], 2)
        self.assertEqual([x["agenda_uid"] for x in result["new_agenda_candidates"]], [12])
        self.assertTrue(result["index_pass_exhausted"])

    def test_live_duplicate_uid_and_invalid_cursor_still_fail_closed(self):
        for payload in (page([11, 11]), page([11], after=[-1, 11]),
                        {"agendas": [], "after": [1, 11]}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                read_index_page(KEY, opener=lambda req, timeout: Response(req, payload))

    def test_cursor_failure_codes_are_fixed_and_preserve_strict_validation(self):
        for payload, old, reason in (
                (page([11], [1]), None, "shape"),
                (page([11], [1, "secret"]), None, "type"),
                (page([11], [-1, 11]), None, "range"),
                (page([11], [0, 0]), None, "range"),
                (page([11], [10**15, 11]), None, "range"),
                (page([11], [0, 10**15]), None, "range"),
                (page([11], [1, 11]), [1, 11], "unchanged"),
                (page([], [1, 11]), None, "empty_page")):
            expected = "invalid_oa_index_cursor_" + reason
            for read in (
                    lambda: _validated_page(payload, PAGE_SIZE, old),
                    lambda: read_index_page(KEY, old, opener=lambda req, timeout:
                                            Response(req, payload))):
                with self.subTest(reason=reason), self.assertRaises(ValueError) as err:
                    read()
                self.assertEqual(str(err.exception), expected)
        self.assertEqual(_validated_page(page([]), PAGE_SIZE, [1, 11]), ([], None))

    def test_zero_sort_component_resumes_both_index_lanes_without_reset(self):
        for sort in (None, "recentlyAddedEvents.desc"):
            urls = []
            def fetch(request, timeout):
                urls.append(request.full_url)
                payload = page([42], [0, 42]) if len(urls) == 1 else page([43])
                return Response(request, payload)
            def reader(key, after, **kwargs):
                return read_index_page(key, after, opener=fetch, **kwargs)
            with self.subTest(sort=sort), tempfile.TemporaryDirectory() as folder:
                state = Path(folder) / "cursor.json"
                first = scan_index_pages([], start_cursor=[1, 41], pages=1,
                                         reader=reader, sort=sort, public_read_key=KEY)
                self.assertEqual(first["next_cursor"], [0, 42])
                self.assertFalse(first["index_pass_exhausted"])
                self.assertFalse(first["publication_ready"])
                _write_state_atomic(state, {"schema": STATE_SCHEMA,
                    "after": first["next_cursor"], "completed_passes": 0})
                restored = load_state(state)
                self.assertEqual(restored["after"], [0, 42])
                second = scan_index_pages([], start_cursor=restored["after"],
                                          pages=1, reader=reader, sort=sort,
                                          public_read_key=KEY)
                self.assertIn("after%5B%5D=0&after%5B%5D=42", urls[1])
                self.assertEqual([x["agenda_uid"] for x in second["new_agenda_candidates"]], [43])
                self.assertTrue(second["index_pass_exhausted"])
                self.assertEqual(second["public_writes"], 0)
        with self.assertRaisesRegex(ValueError, "invalid_oa_index_cursor_unchanged"):
            _validated_page(page([42], [0, 42]), PAGE_SIZE, [0, 42])
        with self.assertRaisesRegex(ValueError, "invalid_oa_index_cursor_empty_page"):
            _validated_page(page([], [0, 42]), PAGE_SIZE, [1, 41])

    def test_invalid_page_and_stale_or_repeat_cursor_fail_closed(self):
        cases = (
            {"agendas": None, "after": None},
            page([1, 1]),
            page([1], after=[1, 99]),  # cursor itself is valid
            page([], after=[1, 9]),
            page([1], after=[1, 3]),
            {"agendas": [row(True)], "after": None},
            {"agendas": [row(1, name="x" * 501)], "after": None},
            {"agendas": [{**row(1), "slug": "INVALID"}], "after": None},
            {"agendas": [{**row(1), "title": ""}], "after": None},
        )
        for x in cases:
            with self.subTest(payload=x):
                # Valid cursor case requires a separate check, not rejection.
                if x.get("after") in ([1, 99], [1, 3]) and x.get("agendas"):
                    rows, after = _validated_page(x, PAGE_SIZE, None)
                    self.assertEqual(len(rows), 1)
                    continue
                with self.assertRaises(ValueError):
                    _validated_page(x, PAGE_SIZE, None)
        with self.assertRaisesRegex(ValueError, "invalid_oa_index_cursor"):
            _validated_page(page([1], after=[1, 2]), PAGE_SIZE, [1, 2])
        with self.assertRaisesRegex(ValueError, "invalid_oa_index_cursor_reuse"):
            state = iter([
                page([1], after=[1, 2]),
                page([2], after=[1, 3]),
                page([3], after=[1, 2]),
            ])
            scan_index_pages([], pages=3, reader=lambda *args, **kwargs: next(state))
        with self.assertRaisesRegex(ValueError, "repeated_oa_agenda"):
            it = iter([page([1], [1, 1]), page([1])])
            scan_index_pages([], pages=2,
                             reader=lambda *args, **kwargs: next(it))

    def test_network_redirection_status_and_bad_key_are_refused(self):
        def fetch_redirect(req, timeout):
            return Response(req, page([1]), redirect="https://fake.invalid")
        with self.assertRaisesRegex(ValueError, "unexpected_oa_index_endpoint"):
            read_index_page(KEY, opener=fetch_redirect)
        with self.assertRaisesRegex(ValueError, "invalid_oa_index_request"):
            read_index_page("oa_sk_admin_key_rejected")
        with self.assertRaisesRegex(ValueError, "invalid_oa_index_request"):
            read_index_page(KEY, after=[True, 10])
        with self.assertRaisesRegex(ValueError, "invalid_oa_index_request"):
            read_index_page(KEY, size=101)

    def test_private_cursor_and_report_are_safe_and_not_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state_path = root / "cursor.json"
            out = root / "unique_report.json"
            self.assertEqual(load_state(state_path)["completed_passes"], 0)
            _write_new_report(out, {"schema": SCHEMA, "public_writes": 0})
            with self.assertRaisesRegex(ValueError, "private_report_must_be_new"):
                _write_new_report(out, {})
            _write_state_atomic(state_path, {
                "schema": STATE_SCHEMA, "after": [1, 42],
                "completed_passes": 0,
            })
            self.assertEqual(load_state(state_path)["after"], [1, 42])
            self.assertEqual(state_path.stat().st_mode & 0o777, 0o600)
            bad = root / "dangling"
            bad.symlink_to(root / "missing")
            with self.assertRaisesRegex(ValueError, "private_state_symlink"):
                load_state(bad)

    def test_bad_read_configs_are_rejected_without_network(self):
        with self.assertRaisesRegex(ValueError, "invalid_oa_index_scan"):
            scan_index_pages([True], reader=lambda *a, **k: None)
        with self.assertRaisesRegex(ValueError, "invalid_oa_index_scan"):
            scan_index_pages([], pages=100, reader=lambda *a, **k: None)
        with self.assertRaisesRegex(ValueError, "invalid_oa_index_scan"):
            scan_index_pages([10, 10], reader=lambda *a, **k: None)

    def test_default_command_is_dry_run_and_produces_no_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cfg = root / "sources.json"
            cfg.write_text(json.dumps({
                "schema": "ptitesondes.sources.v1",
                "openagenda_agendas": [111, 222]}), encoding="utf-8")
            state, report = root / "state.json", root / "result.json"
            args = ["cmd", "--private-source-config", str(cfg),
                    "--private-cursor-state", str(state),
                    "--output-private-report", str(report)]
            with patch.object(sys, "argv", args):
                with patch.dict(os.environ, {"OPENAGENDA_READ_KEY": ""}):
                    main()
            self.assertFalse(state.exists())
            self.assertFalse(report.exists())


if __name__ == "__main__":
    unittest.main()
