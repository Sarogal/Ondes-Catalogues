import hashlib
import unittest
from datetime import date

from scripts import music_wacken_lineup_preview as reader
from scripts import music_wacken_rendered_capture as capture

TODAY = date(2026, 12, 27)
URL = reader.SOURCE + "#/bandfilter"


def card(slug, badge=""):
    return ('<a href="#/bandfilter/' + slug + '#artistdetail">'
            '<h5 class="card-title text-center">' + slug + '</h5>'
            + badge + '</a>')


class Page:
    """Fake already-rendered page; no browser, network or filesystem access."""
    def __init__(self, *, url=URL, result=None, after=None):
        self.url = url
        self.result = result
        self.after = after
        self.evaluations = 0

    def evaluate(self, script, args):
        self.evaluations += 1
        assert script == capture.CAPTURE
        assert args == {"maxBytes": reader.MAX_BYTES, "maxRows": reader.MAX_ROWS}
        if self.after is not None:
            self.url = self.after
        return self.result


def snapshot(slugs):
    return {"url": URL, "html": '<div id="artistlist">' + "".join(
        card(s, '<h5 class="card-title special-band-badge">Special</h5>' if i == 0 else "")
        for i, s in enumerate(slugs)) + '</div>',
        "hrefs": ["#/bandfilter/" + s + "#artistdetail" for s in slugs]}


class CaptureTests(unittest.TestCase):
    def run_capture(self, page):
        return capture.capture(page, edition=2027, observed_on=TODAY, today=TODAY)

    def test_exact_fragment_and_count_preserved(self):
        data = snapshot(["band-" + str(i) for i in range(95)])
        page = Page(result=data)
        fragment, report = self.run_capture(page)
        self.assertEqual(fragment, data["html"].encode())
        self.assertEqual(report["documentSha256"], hashlib.sha256(fragment).hexdigest())
        self.assertEqual(len(report["rows"]), 95)
        self.assertEqual(page.evaluations, 1)
        self.assertFalse(report["sourceAuthenticated"])
        self.assertFalse(report["publicationAllowed"])

    def test_wrong_filter_or_origin_does_not_evaluate(self):
        for url in (reader.SOURCE + "#/bandfilter/one#artistdetail",
                    reader.SOURCE + "?filter=metal", "https://example.org/"):
            page = Page(url=url, result=snapshot(["one"]))
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.run_capture(page)
            self.assertEqual(page.evaluations, 0)

    def test_changed_page_and_absent_shell_rejected(self):
        for page in (Page(result=None), Page(result=snapshot(["one"]), after="https://example.org/"),
                     Page(result=dict(snapshot(["one"]), url=reader.SOURCE))):
            with self.assertRaises(ValueError):
                self.run_capture(page)

    def test_inventory_mismatch_duplicate_or_invalid_link_rejected(self):
        valid = snapshot(["one", "two"])
        for hrefs in (valid["hrefs"][:1], list(reversed(valid["hrefs"])),
                      [valid["hrefs"][0]] * 2, ["#/bandfilter/invalid%2F#artistdetail"]):
            with self.subTest(hrefs=hrefs), self.assertRaises(ValueError):
                self.run_capture(Page(result=dict(valid, hrefs=hrefs)))
