"""Offline contract tests for the paged Wikidata musical directory."""
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest

import wikidata_music_pages as m

DAY = dt.date(2026, 11, 30)
GENRE = "Q38848"


def row(qid, label="Example band", **extra):
    return {"item": {"type": "uri", "value": m.ENTITY + qid},
            "itemLabel": {"type": "literal", "value": label}, **extra}


def result(*rows):
    return {"results": {"bindings": list(rows)}}


class WikiMusicPageTests(unittest.TestCase):
    def test_bounded_entity_page_before_optional_claims(self):
        q = m.query(GENRE, "Q123", 10)
        self.assertIn("SELECT DISTINCT ?item", q)
        self.assertIn("wdt:P136 wd:Q38848", q)
        self.assertIn('FILTER(STR(?item) > "http://www.wikidata.org/entity/Q123")', q)
        self.assertLess(q.index("LIMIT 10"), q.index("OPTIONAL"))
        self.assertNotIn("OFFSET", q)
        self.assertNotIn("P279*", q)
        for args in [("Q0", "", 1), (GENRE, 'Q1")', 1),
                     (GENRE, "", 0), (GENRE, "", 101), (GENRE, "", True)]:
            with self.assertRaises(m.PageError):
                m.query(*args)

    def test_cursor_counts_entities_not_rows_and_preserves_claims(self):
        first = m.make_page(GENRE, DAY, limit=2, request=lambda q:
            result(row("Q1"), row("Q1", mbid={"type": "literal", "value": "example"}), row("Q10")))
        self.assertEqual(first["artistCount"], 2)
        self.assertEqual(first["rowCount"], 3)
        self.assertEqual(first["nextCursor"], "Q10")
        self.assertFalse(first["complete"])
        self.assertFalse(first["publicationAllowed"])
        self.assertFalse(first["identityAuthenticated"])
        self.assertFalse(first["genreAuthenticated"])
        self.assertFalse(first["concertVerified"])
        self.assertEqual(first["approvalsProposed"], 0)
        self.assertEqual(first["sourceLicense"], "CC0-1.0")
        def next_request(q):
            self.assertIn("entity/Q10", q)
            return result(row("Q2"))
        second = m.make_page(GENRE, DAY, previous=first, limit=2, request=next_request)
        self.assertTrue(second["complete"])
        self.assertEqual(second["previousCursor"], "Q10")
        self.assertEqual(second["nextCursor"], "Q2")
        self.assertEqual(second["artistCount"], 1)

    def test_bad_rows_hold_checkpoint(self):
        for response in [result(row("Q0")), result(row("Q1", "")),
                         result(row("Q2"), row("Q1")),
                         result(row("Q1"), row("Q2"), row("Q3")),
                         {"results": {}},
                         result(*[row("Q1")] * (m.MAX_ROWS + 1))]:
            with self.subTest(length=len(str(response))):
                with self.assertRaises(m.PageError):
                    m.make_page(GENRE, DAY, limit=2, request=lambda q: response)

    def test_overlap_wrong_genre_and_cursor_tampering_are_rejected(self):
        first = m.make_page(GENRE, DAY, limit=1, request=lambda q: result(row("Q10")))
        for old in [dict(first, genreQid="Q3071"), dict(first, nextCursor="Q99"),
                    dict(first, publicationAllowed=True), dict(first, complete=True)]:
            with self.assertRaises(m.PageError):
                m.make_page(GENRE, DAY, previous=old, limit=1, request=lambda q: result())
        with self.assertRaises(m.PageError):
            m.make_page(GENRE, DAY, previous=first, limit=1, request=lambda q: result(row("Q10")))

    def test_empty_page_is_complete_and_cannot_restart_implicitly(self):
        first = m.make_page(GENRE, DAY, limit=1, request=lambda q: result())
        self.assertTrue(first["complete"])
        self.assertEqual(first["nextCursor"], "")
        with self.assertRaises(m.PageError):
            m.make_page(GENRE, DAY, previous=first, limit=1, request=lambda q: result())

    def test_immutable_page_atomic_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "p1.json"
            first = m.make_page(GENRE, DAY, request=lambda q: result(row("Q1")))
            m.save_new_page(target, first)
            self.assertEqual(json.loads(target.read_text("utf-8")), first)
            with self.assertRaises(FileExistsError):
                m.save_new_page(target, dict(first, artistCount=999))
            self.assertEqual(json.loads(target.read_text("utf-8")), first)
            self.assertEqual(list(Path(tmp).iterdir()), [target])

    def test_service_hold_propagates_without_retry(self):
        requests = []
        def unavailable(q):
            requests.append(q)
            raise m.ServiceHeld("http_429", 3600)
        with self.assertRaises(m.ServiceHeld):
            m.make_page(GENRE, DAY, request=unavailable)
        self.assertEqual(len(requests), 1)
        self.assertGreaterEqual(m.retry_seconds("900"), 900)
        self.assertGreaterEqual(m.retry_seconds(None), 60)


if __name__ == "__main__":
    unittest.main()
