import copy
import json
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from scripts import music_wacken_lineup_preview as reader
from scripts import music_wacken_private_research as memory

TODAY = date(2026, 12, 27)


def card(slug, label):
    return (f'<a href="#/bandfilter/{slug}#artistdetail">'
            f'<h5 class="card-title text-center">{label}</h5></a>')


class WackenPrivateResearchTests(unittest.TestCase):
    def observe(self, state, html, **changes):
        args = dict(source=reader.SOURCE, edition=2027, observed_on=TODAY,
                    today=TODAY, document=html.encode())
        args.update(changes)
        return memory.observe(state, **args)

    def test_roundtrip_replay_and_new_roster_preserve_history(self):
        initial = memory.empty()
        html = card("one", "Same") + card("two", "Same")
        first = self.observe(initial, html)
        self.assertEqual(initial, memory.empty())
        restored = json.loads(json.dumps(first))
        replay = self.observe(restored, html)
        self.assertEqual(replay, first)
        self.assertIsNot(replay, restored)
        second = self.observe(restored, card("one", "Changed"))
        self.assertEqual(len(second["snapshots"]), 2)
        key = next(iter(first["snapshots"]))
        self.assertEqual(second["snapshots"][key], first["snapshots"][key])
        self.assertEqual(len(second["snapshots"][key]["rows"]), 2)
        self.assertFalse(second["publicationAllowed"])

    def test_conflicting_declaration_and_invalid_document_are_rejected(self):
        html = card("one", "Example")
        first = self.observe(memory.empty(), html)
        saved = copy.deepcopy(first)
        for changes in ({"edition": 2026}, {"source": reader.SOURCE + "?other"},
                        {"document": b"<h1>404</h1>"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.observe(first, html, **changes)
        self.assertEqual(first, saved)

    def test_no_eviction_at_capacity_but_exact_replay_allowed(self):
        with patch.object(memory, "MAX_SNAPSHOTS", 1):
            html = card("one", "Example")
            first = self.observe(memory.empty(), html)
            self.assertEqual(self.observe(first, html), first)
            with self.assertRaises(ValueError):
                self.observe(first, card("two", "Other"))

    def test_tampered_prior_cannot_grant_authority(self):
        first = self.observe(memory.empty(), card("one", "Example"))
        key = next(iter(first["snapshots"]))
        for field, value in (("sourceAuthenticated", True), ("publicationAllowed", True),
                             ("approvalsProposed", 1), ("editionVerified", True),
                             ("observedOn", (TODAY + timedelta(days=1)).isoformat())):
            altered = copy.deepcopy(first)
            altered["snapshots"][key][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.observe(altered, card("two", "Other"))
        altered = copy.deepcopy(first)
        altered["snapshots"][key]["rows"][0]["nameKey"] = "wrong"
        with self.assertRaises(ValueError):
            memory.validate(altered, today=TODAY)
