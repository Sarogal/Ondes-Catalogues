"""Synthetic fixtures mirror the observed 2027 daily HTML, no network."""
from datetime import date
import unittest

from scripts import music_summer_breeze_preview as reader
from scripts import music_summer_breeze_private_research as memory

TODAY = date(2026,12,28)


def card(i, label=None, kind="band"):
    return (f'<li class="lineup-day__{kind}">'
            f'<a href="https://www.summer-breeze.de/en/bands/artist-{i}/">'
            f'{label if label is not None else "Band "+str(i)}</a></li>')


def page(counts=(7,29,28,27)):
    sections = []
    i = 1
    for (day,weekday),count in zip(reader.DAYS.items(),counts):
        rows = []
        for n in range(count):
            rows.append(card(i,label="Artist &amp; Guest<br> Special" if i==1 else None,
                             kind="headliner" if n==0 else "band"))
            i += 1
        sections.append(f'<section class="lineup-day"><header class="lineup-by-day__header">'
                        f'<h3 class="lineup-by-day__dayname"><time datetime="{day}">{weekday}</time></h3>'
                        '<a class="button" href="https://www.sbtix.de/">Tickets</a></header>'
                        '<ul>'+''.join(rows)+'</ul></section>')
    return ('<!doctype html><html><body><a href="https://www.summer-breeze.de/en/bands/">Bands</a>'
            '<div class="lineup-by-day">'+''.join(sections)+'</div>'
            '<a href="https://www.summer-breeze.de/en/bands/outside-999/">Outside</a></body></html>').encode()


def preview(document=None, **kw):
    args = dict(source=reader.SOURCE,edition=2027,observed_on=TODAY,today=TODAY,
                document=page() if document is None else document)
    args.update(kw)
    return reader.preview(**args)


class SummerBreezePreviewTests(unittest.TestCase):
    def test_four_days_91_rows_and_text_only(self):
        out = preview()
        self.assertEqual(len(out["rows"]),91)
        self.assertEqual(out["rows"][0]["label"],"Artist & Guest Special")
        self.assertEqual({r["announcedDay"] for r in out["rows"]},set(reader.DAYS))
        self.assertEqual(len({r["profileUrl"] for r in out["rows"]}),91)
        self.assertFalse(any(r["label"]=="Outside" for r in out["rows"]))
        self.assertTrue(all(r["requiresIdentityReview"] for r in out["rows"]))
        self.assertTrue(all(out[k] is False for k in ("editionVerified","sourceAuthenticated",
                                                "performanceVerified","publicationAllowed")))
        self.assertEqual(out["approvalsProposed"],0)

    def test_wrong_date_empty_day_duplicate_card_malformed_and_wrong_profile_rejected(self):
        valid = page()
        for bad in (page((7,29,28)),page((7,0,28,27)),
                    valid.replace(b"2027-08-19",b"2026-08-19"),
                    valid.replace(b"Wednesday</time>",b"Thursday</time>"),
                    valid.replace(b"artist-2/",b"artist-1/"),
                    valid.replace(b"lineup-day__headliner",b"unknown",1),
                    valid.replace(b"www.summer-breeze.de/en/bands/artist-2/",b"example.com/en/bands/artist-2/"),
                    valid.replace(b"</section>",b"",1),
                    valid.replace(b"Band 2</a>",b"</a>"),
                    b"<h1>Unavailable</h1>"):
            with self.subTest(bad=bad[:100]),self.assertRaises(ValueError):
                preview(bad)
        with self.assertRaises(ValueError):
            preview(source="https://example.com/")
        with self.assertRaises(ValueError):
            preview(edition=2026)

    def test_same_spelling_different_profiles_not_merged(self):
        out = preview(page().replace(b"Band 3</a>",b"Band 2</a>"))
        rows = [r for r in out["rows"] if r["label"]=="Band 2"]
        self.assertEqual(len(rows),2)
        self.assertNotEqual(rows[0]["profileUrl"],rows[1]["profileUrl"])

    def test_private_append_and_replay_no_admissions(self):
        args = dict(source=reader.SOURCE,edition=2027,observed_on=TODAY,today=TODAY)
        old = memory.observe(memory.empty(),document=page(),**args)
        self.assertEqual(memory.observe(old,document=page(),**args),old)
        newer = memory.observe(old,document=page().replace(b"Band 2</a>",b"Another</a>"),**args)
        self.assertEqual(len(newer["snapshots"]),2)
        self.assertTrue(all(newer["snapshots"][k]==v for k,v in old["snapshots"].items()))
        report = next(iter(newer["snapshots"].values()))
        report["sourceAuthenticated"] = True
        with self.assertRaises(ValueError):
            memory.validate(newer,today=TODAY)
