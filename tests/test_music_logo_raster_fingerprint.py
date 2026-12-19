"""Offline synthetic logos: shape invariance and conservative raster refusal."""
import io
import os
import unittest

from scripts import music_logo_raster_fingerprint as logo

try:
    from PIL import Image, ImageDraw
except ImportError:
    if os.environ.get("GO_REAL_POSTER_OCR") == "1":
        raise
    Image = None


def sample(scale=1, pad=12, color="black", bg="white", transparent=False, other=False):
    mode = "RGBA" if transparent else "RGB"
    image = Image.new(mode, (100*scale + 2*pad, 50*scale + 2*pad),
                      (0,0,0,0) if transparent else bg)
    d = ImageDraw.Draw(image)
    def rect(x0,y0,x1,y1):
        d.rectangle((pad+x0*scale,pad+y0*scale,pad+x1*scale-1,pad+y1*scale-1),
                    fill=color)
    if other:
        rect(0,0,100,10)
        rect(0,40,100,50)
        rect(45,0,55,50)
    else:
        rect(0,0,10,50)
        rect(0,20,45,30)
        rect(35,0,45,50)
        rect(60,0,100,10)
        rect(60,0,70,50)
        rect(60,20,95,30)
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


@unittest.skipUnless(Image is not None, "Pillow available in dedicated OCR job")
class LogoRasterTests(unittest.TestCase):
    def fp(self, **kw):
        return logo.fingerprint("image/png", sample(**kw))

    def test_scale_padding_color_and_transparent_variants(self):
        original = self.fp()
        for other in (self.fp(scale=3,pad=30), self.fp(color="white",bg="black"),
                      self.fp(color="red",transparent=True)):
            score = logo.compare(original,other)
            self.assertGreaterEqual(score["shapeOverlapBasisPoints"], 9700)
            self.assertFalse(score["sameBytes"])
            self.assertFalse(score["artistIdentityVerified"])

    def test_distinct_geometry_is_not_an_identity(self):
        original = self.fp()
        score = logo.compare(original,self.fp(other=True))
        self.assertLess(score["shapeOverlapBasisPoints"], 6500)
        self.assertTrue(score["reviewOnly"])
        self.assertFalse(score["eventPublicationAllowed"])
        self.assertTrue(logo.compare(original,original)["sameBytes"])
        self.assertEqual(logo.compare(original,original)["shapeOverlapBasisPoints"], 10000)

    def test_flat_background_and_textured_border_rejected(self):
        for noisy in (False, True):
            img = Image.new("RGB",(100,100),"white")
            if noisy:
                ImageDraw.Draw(img).rectangle((0,0,25,25),fill="black")
            buf = io.BytesIO()
            img.save(buf,format="PNG")
            with self.assertRaises(ValueError):
                logo.fingerprint("image/png",buf.getvalue())

    def test_wrong_mime_corruption_and_bounds(self):
        for mime,data in (("image/svg+xml",b"<svg/>"),("image/jpeg",sample()),
                          ("image/png",b"not an image"),
                          ("image/png",b"x"*(logo.MAX_BYTES+1))):
            with self.assertRaises(ValueError):
                logo.fingerprint(mime,data)
        img = Image.new("L",(logo.MAX_SIDE+1,8))
        buf = io.BytesIO()
        img.save(buf,format="PNG")
        with self.assertRaises(ValueError):
            logo.fingerprint("image/png",buf.getvalue())

    def test_fingerprint_validation_refuses_changed_profile_or_mask(self):
        a = self.fp()
        for changes in ({"profile":"other"},{"mask":"0"*1024},{"reviewOnly":False}):
            with self.assertRaises(ValueError):
                logo.compare(a,{**a,**changes})





@unittest.skipUnless(Image is not None, "Pillow available in dedicated OCR job")
class LogoSearchTests(unittest.TestCase):
    def record(self, ident, **kw):
        return {"reference": {"artistSource": "concert", "artistReference": ident},
                "fingerprint": logo.fingerprint("image/png", sample(**kw)),
                "recognitionAllowed": True, "reviewOnly": True,
                "artistIdentityVerified": False, "eventPublicationAllowed": False}

    def rank(self, refs):
        return logo.rank_crop("image/png", sample(scale=2, color="white", bg="black"),
                              refs, private_use_authorized=True)

    def test_variant_dedup_and_no_publication(self):
        result = self.rank([self.record("a"), self.record("a", scale=2),
                            self.record("b", other=True)])
        self.assertEqual(result["status"], "review_candidate")
        self.assertEqual([x["artistReference"] for x in result["candidates"]], ["a"])
        for flag in ("eventPublicationAllowed", "publicationAllowed", "artistIdentityVerified"):
            self.assertFalse(result[flag])

    def test_collisions_remain_ambiguous(self):
        a, b = self.record("a"), self.record("b")
        self.assertEqual(self.rank([a,b]), self.rank([b,a]))
        self.assertEqual(self.rank([a,b])["status"], "ambiguous")
        self.assertEqual(self.rank([self.record("b", other=True)])["status"], "no_match")
        self.assertEqual(self.rank([])["candidates"], [])

    def test_private_authorization_and_acquisition_only_records(self):
        with self.assertRaises(ValueError):
            logo.rank_crop("image/png", sample(), [], private_use_authorized=False)
        with self.assertRaises(ValueError):
            self.rank([dict(self.record("a"), recognitionAllowed=False)])

    def test_poster_regions_and_background(self):
        image = Image.new("RGB", (300, 100), "white")
        image.paste(Image.open(io.BytesIO(sample())), (0, 0))
        data = io.BytesIO()
        image.save(data, format="PNG")
        out = logo.review_poster("image/png", data.getvalue(),
            [[0, 0, 124, 74], [150, 0, 290, 90]], [self.record("a")],
            private_use_authorized=True)
        self.assertEqual([r["status"] for r in out["regions"]], ["review_candidate", "unreadable"])
        self.assertFalse(out["eventPublicationAllowed"])
        with self.assertRaises(ValueError):
            logo.review_poster("image/png", data.getvalue(), [[0, 0, 301, 50]], [],
                               private_use_authorized=True)


if __name__ == "__main__":
    unittest.main()
