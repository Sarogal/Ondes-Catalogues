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


if __name__ == "__main__":
    unittest.main()
