"""Offline scheduler tests; real dependencies exercised after their integration."""
import copy
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest

import wikidata_music_cycle as m

NOW = dt.datetime(2026, 11, 30, 21, 0, tzinfo=dt.timezone.utc)
E, F = {}, {}
PREFIX = "http://www.wikidata.org/entity/"


class PageError(ValueError):
    pass


class Held(PageError):
    def __init__(self, delay):
        self.retry_after = delay


def seed(e, f, today, *, prior=None, wikidata=None):
    old = prior or {"wikidataCandidates": {}}
    candidates = dict(old["wikidataCandidates"])
    if wikidata:
        for row in wikidata["results"]["bindings"]:
            qid = row["item"]["value"][len(PREFIX):]
            candidates[qid] = {"qid": qid}
    return {"schema": m.RESEARCH_SCHEMA, "publicationAllowed": False,
            "approvalsProposed": 0, "wikidataCandidates": candidates}


def page(genre, today, *, previous=None, limit=100, complete=False, qid=None):
    cursor = previous["nextCursor"] if previous else ""
    qid = qid or {"Q38848": "Q1", "Q83270": "Q2", "Q3071": "Q3"}.get(genre, genre)
    return {"schema": m.PAGE_SCHEMA, "genreQid": genre, "complete": complete,
            "publicationAllowed": False, "approvalsProposed": 0,
            "previousCursor": cursor, "nextCursor": qid, "artistCount": 1,
            "results": {"bindings": [{"item": {"value": PREFIX + qid}}]}}


def step(now=NOW, *, prior=None, collect=page, build=seed):
    return m.step(E, F, now, prior=prior, collect=collect, build=build,
                  held_error=Held, page_error=PageError)


class MusicCycleTests(unittest.TestCase):
    def test_seed_and_one_page_then_global_cooldown(self):
        calls = []
        def collect(*args, **kwargs):
            calls.append(args[0])
            return page(*args, **kwargs)
        first = step(collect=collect)
        self.assertEqual(first["lastOutcome"], "page_ingested")
        self.assertEqual(first["successfulPages"], 1)
        self.assertEqual(list(first["research"]["wikidataCandidates"]), ["Q1"])
        held = step(NOW + dt.timedelta(minutes=59), prior=first, collect=collect)
        self.assertEqual(held["lastOutcome"], "cooldown")
        self.assertEqual(calls, ["Q38848"])
        second = step(NOW + dt.timedelta(hours=1), prior=held, collect=collect)
        self.assertEqual(calls, ["Q38848", "Q83270"])
        self.assertEqual(set(second["research"]["wikidataCandidates"]), {"Q1", "Q2"})
        self.assertFalse(second["publicationAllowed"])

    def test_http_hold_is_global_and_survives_reload(self):
        calls = []
        def hold(*args, **kwargs):
            calls.append(args[0])
            raise Held(10800)
        first = step(collect=hold)
        self.assertEqual(first["lastOutcome"], "service_held")
        self.assertEqual(first["pages"], {})
        self.assertEqual(first["nextGenreIndex"], 0)
        self.assertEqual(m.timestamp(first["notBefore"]), NOW + dt.timedelta(hours=3))
        restored = json.loads(json.dumps(first))
        held = step(NOW + dt.timedelta(hours=2), prior=restored, collect=hold)
        self.assertEqual(calls, ["Q38848"])
        self.assertEqual(held["notBefore"], first["notBefore"])
        resumed = step(NOW + dt.timedelta(hours=3), prior=held)
        self.assertEqual(resumed["successfulPages"], 1)
        self.assertIn("Q38848", resumed["pages"])

    def test_retry_after_starts_at_response_time(self):
        def held(*args, **kwargs):
            raise Held(10800)
        result = m.step(E, F, NOW, prior=None, collect=held, build=seed,
                        held_error=Held, page_error=PageError,
                        clock=lambda: NOW + dt.timedelta(seconds=24))
        self.assertEqual(m.timestamp(result["notBefore"]),
                         NOW + dt.timedelta(hours=3, seconds=24))

    def test_invalid_page_does_not_move_cursor(self):
        first = step()
        def invalid(*args, **kwargs):
            raise PageError()
        held = step(NOW + dt.timedelta(hours=1), prior=first, collect=invalid)
        self.assertEqual(held["lastOutcome"], "invalid_page_held")
        self.assertEqual(held["pages"], first["pages"])
        self.assertEqual(held["nextGenreIndex"], first["nextGenreIndex"])
        self.assertEqual(held["successfulPages"], 1)

    def test_all_genres_rotate_resume_and_complete(self):
        seen = []
        def collect(genre, today, **kwargs):
            seen.append((genre, kwargs["previous"]))
            return page(genre, today, **kwargs, complete=True)
        s = None
        for i in range(len(m.GENRES)):
            s = step(NOW + dt.timedelta(hours=i), prior=s, collect=collect)
        self.assertEqual([x[0] for x in seen], list(m.GENRES))
        final = step(NOW + dt.timedelta(hours=len(m.GENRES)), prior=s, collect=collect)
        self.assertEqual(final["lastOutcome"], "initial_genre_scan_complete")
        self.assertEqual(len(seen), len(m.GENRES))
        self.assertEqual(final["successfulPages"], len(m.GENRES))

    def test_incomplete_genre_resumes_after_other_genres(self):
        s = None
        for i in range(3):
            s = step(NOW + dt.timedelta(hours=i), prior=s)
        # Finish the additional genres once; the legacy first page remains.
        for i in range(3, len(m.GENRES)):
            s = step(NOW + dt.timedelta(hours=i), prior=s,
                     collect=lambda *args, **kwargs: page(*args, **kwargs, complete=True))
        before = set(s["research"]["wikidataCandidates"])
        def collect(genre, today, **kwargs):
            self.assertEqual(genre, "Q38848")
            self.assertEqual(kwargs["previous"]["nextCursor"], "Q1")
            return page(genre, today, **kwargs, qid="Q4")
        resumed = step(NOW + dt.timedelta(hours=len(m.GENRES)), prior=s, collect=collect)
        self.assertEqual(resumed["pages"]["Q38848"]["nextCursor"], "Q4")
        self.assertEqual(set(resumed["research"]["wikidataCandidates"]), before | {"Q4"})

    def test_legacy_completed_checkpoint_can_expand_without_reset(self):
        s = None
        for i in range(3):
            s = step(NOW + dt.timedelta(hours=i), prior=s,
                     collect=lambda *args, **kwargs: page(*args, **kwargs, complete=True))
        # Simulate the old three-genre scheduler wrapping to index zero.
        s["nextGenreIndex"] = 0
        prior = json.loads(json.dumps(s))
        resumed = step(NOW + dt.timedelta(hours=3), prior=prior)
        self.assertIn(m.GENRES[3], resumed["pages"])
        for key in m.GENRES[:3]:
            self.assertEqual(resumed["pages"][key], prior["pages"][key])
        self.assertTrue(set(prior["research"]["wikidataCandidates"]) <=
                        set(resumed["research"]["wikidataCandidates"]))
        self.assertEqual(resumed["successfulPages"], 4)

    def test_failed_or_partial_ingestion_cannot_advance_state(self):
        first = step()
        before = copy.deepcopy(first)
        def discards(e, f, today, **kwargs):
            return seed(e, f, today)
        def fails(e, f, today, **kwargs):
            if kwargs.get("wikidata"):
                raise ValueError("failed")
            return seed(e, f, today, **kwargs)
        for builder in (discards, fails):
            with self.assertRaises(ValueError):
                step(NOW + dt.timedelta(hours=1), prior=first, build=builder)
            self.assertEqual(first, before)

    def test_atomic_state_storage_and_invalid_state_preserve_previous(self):
        first = step()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "research.json"
            m.write_state(path, first)
            self.assertEqual(m.read_json(path), first)
            for bad in (dict(first, publicationAllowed=True),
                        dict(first, research=None),
                        dict(first, notBefore="2026-11-30T00:00:00")):
                with self.assertRaises(ValueError):
                    m.write_state(path, bad)
                self.assertEqual(m.read_json(path), first)
            self.assertEqual(list(Path(tmp).iterdir()), [path])


if __name__ == "__main__":
    unittest.main()
