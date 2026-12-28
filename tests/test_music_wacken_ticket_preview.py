"""Synthetic markup mirrors the observed public Wacken 2027 ticket page."""
from datetime import date
import unittest

from scripts import music_wacken_ticket_preview as reader
from scripts import music_wacken_private_research as memory
from scripts import music_wacken_lineup_preview as rolling

DAY = date(2026, 12, 28)


def page(count=80):
    grids = []
    for kind, size in reader.GRIDS.items():
        items = []
        for i in range(size):
            items.append(f'<figure class="{kind}__item {kind}__item--{i+1}">'
                         f'<img src="/fileadmin/images/general/themen/Bilder2027/woa_27_bandlogos_{kind}_{i}.png"'
                         f' alt="Headliner {kind} {i}"></figure>')
        grids.append(f'<div class="{kind}">' + "".join(items) + '</div>')
    list_html = []
    for i in range(count):
        name = f"Band {i}"
        if i == 1:
            name = '<span class="text-red">Band 1</span>'
        list_html.append(f'<span class="band">{name} · </span>')
        if i % 4 == 3:
            list_html.append('<span class="band-break"></span>')
    return ('<!doctype html><html><head><title>Tickets 2027 - Band Announcement | Wacken Open Air</title>'
            '</head><body><div id="page-content"><div><h2>Line Up</h2>'
            + "".join(grids) + '<h2 class="text-center woa-bandlist">'
            + "".join(list_html) + '</h2></div></div><img alt="Sponsor" src="/sponsor.png"></body></html>').encode()


class TicketPreviewTests(unittest.TestCase):
    def preview(self, doc):
        return reader.preview(reader.SOURCE, reader.EDITION, DAY, DAY, doc)

    def test_exact_95_labels_with_no_synthetic_source_ids_or_image_requests(self):
        out = self.preview(page())
        self.assertEqual(len(out["rows"]), 95)
        self.assertEqual(sum(r["observedIn"] == "headliner_alt" for r in out["rows"]), 15)
        self.assertEqual(sum(r["observedIn"] == "band_text" for r in out["rows"]), 80)
        self.assertEqual(out["rows"][16]["label"], "Band 1")
        self.assertTrue(all(set(r) == reader.ROW_FIELDS for r in out["rows"]))
        self.assertTrue(all(out[k] is False for k in (
            "sourceAuthenticated", "editionVerified", "performanceVerified", "publicationAllowed")))

    def test_missing_grid_bad_alt_duplicate_ambiguous_or_unclosed_refused(self):
        valid = page()
        for bad in (valid.replace(b'woa-img-grid-5"', b'other"'),
                    valid.replace(b' alt="Headliner woa-img-grid-5 0"', b''),
                    valid.replace(b'Band 2', b'Band 1'),
                    valid.replace(b'Band 2', 'Band 2 · Band 3'.encode()),
                    valid.replace(b'</h2></div></div>', b'</div>'),
                    valid.replace(b'Tickets 2027', b'Tickets 2026'),
                    b'<html>unavailable</html>', valid.replace(b'<span class="band">', b'<b>', 1)):
            with self.subTest(bad=bad[:100]), self.assertRaises(ValueError):
                self.preview(bad)

    def test_coexists_with_existing_rolling_memory_without_rewriting_history(self):
        old = memory.observe(memory.empty(), source=rolling.SOURCE, edition=2027,
                    observed_on=DAY, today=DAY,
                    document=b'<a href="#/bandfilter/one#artistdetail"><h5 class="card-title text-center">One</h5></a>')
        new = memory.observe(old, source=reader.SOURCE, edition=2027, observed_on=DAY,
                             today=DAY, document=page())
        self.assertEqual(len(new["snapshots"]), 2)
        self.assertTrue(all(new["snapshots"][k] == v for k,v in old["snapshots"].items()))
        self.assertEqual(memory.observe(new, source=reader.SOURCE, edition=2027,
                         observed_on=DAY, today=DAY, document=page()), new)
        ticket = next(r for r in new["snapshots"].values() if r["source"] == reader.SOURCE)
        ticket["rows"][0]["sourceArtistSlug"] = "invented"
        with self.assertRaises(ValueError):
            memory.validate(new, today=DAY)
