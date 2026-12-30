import io
import unittest
from scripts import music_poster_regions as regions
try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None


@unittest.skipUnless(Image is not None, "Pillow required")
class PosterRegionsTests(unittest.TestCase):
    def poster(self, textured=False):
        im = Image.new("RGB", (400, 300), "white")
        d = ImageDraw.Draw(im)
        for x,y in [(30,30),(230,30),(130,180)]:
            d.rectangle((x,y,x+100,y+12), fill="black")
            d.rectangle((x,y,x+12,y+50), fill="black")
            d.rectangle((x+88,y,x+100,y+50), fill="black")
        if textured:
            d.rectangle((0,0,20,20), fill="black")
        out = io.BytesIO()
        im.save(out, format="PNG")
        return out.getvalue()

    def test_three_separate_regions(self):
        boxes = regions.propose("image/png", self.poster())
        self.assertEqual(len(boxes), 3)
        self.assertTrue(boxes[0][2] < boxes[1][0])
        self.assertTrue(boxes[1][3] < boxes[2][1])

    def test_review_only(self):
        out = regions.review("image/png", self.poster(), [], private_use_authorized=True)
        self.assertEqual(len(out["regions"]), 3)
        self.assertFalse(out["publicationAllowed"])
        self.assertTrue(all(r["status"] == "no_match" for r in out["regions"]))

    def test_textured_border_and_unauthorized(self):
        self.assertEqual(regions.propose("image/png", self.poster(True)), [])
        with self.assertRaises(ValueError):
            regions.review("image/png", self.poster(), [], private_use_authorized=False)
        with self.assertRaises(ValueError):
            regions.propose("image/jpeg", self.poster())
