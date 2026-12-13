"""Synthetic Commons API responses, not network access or rights clearance."""
import copy
import hashlib
import unittest
from urllib.parse import quote

from scripts import music_visual_encyclopedia as visual
from scripts import music_commons_logo_metadata as commons
from test_music_visual_encyclopedia import entity,claim,TODAY
import test_music_visual_encyclopedia as fixtures
from test_music_common_name_index import build

NAME="Fixture logo.svg"


def response(name=NAME):
    encoded=name.replace(" ","_")
    h=hashlib.md5(encoded.encode(),usedforsecurity=False).hexdigest()
    return {"batchcomplete":True,"query":{"pages":[{
        "pageid":123,"ns":6,"title":"File:"+name,"imagerepository":"local",
        "imageinfo":[{"canonicaltitle":"File:"+name,
          "timestamp":"2026-01-01T10:00:00Z","sha1":"a"*40,
          "size":4200,"width":300,"height":120,
          "mime":"image/svg+xml" if name.endswith(".svg") else "image/png",
          "mediatype":"DRAWING" if name.endswith(".svg") else "BITMAP",
          "url":"https://upload.wikimedia.org/wikipedia/commons/"+h[0]+"/"+h[:2]+"/"+quote(encoded),
          "extmetadata":{"License":{"value":"cc-by-sa-4.0"},
              "LicenseShortName":{"value":"CC BY-SA 4.0"},
              "LicenseUrl":{"value":"https://creativecommons.org/licenses/by-sa/4.0/"},
              "Artist":{"value":"<b>Fixture author</b>"},"Copyrighted":{"value":"True"}}
        }]}]}}


class CommonsLogoMetadataTests(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.MusicVisualEncyclopediaTests()
        self.case.setUp()
        self.key=self.case.key
        self.state=self.case.observe(visual.empty(),entity(claim(NAME),claim("Fixture.png")))
        self.index=build(today=TODAY)

    def qualify(self,raw=None,name=NAME,index=None,state=None):
        state=self.state if state is None else state
        raw=response(name) if raw is None else raw
        before=copy.deepcopy((state,raw))
        r=commons.qualify(state,raw,identity_key=self.key,name=name,
                          index=self.index if index is None else index,today=TODAY)
        self.assertEqual((state,raw),before)
        for flag in commons.FLAGS:
            self.assertFalse(r[flag])
        self.assertNotIn("Fixture author",repr(r))
        return r

    def test_exact_metadata_and_vector_review(self):
        r=self.qualify()
        self.assertEqual(r["licenseStatus"],"recognized_license_candidate")
        self.assertTrue(r["vectorReviewRequired"])
        self.assertEqual(r["declaredSha1"],"a"*40)
        self.assertEqual(r["wikidataRevision"],100)
        self.assertFalse(self.qualify(name="Fixture.png")["vectorReviewRequired"])

    def test_license_restrictions_unknown_and_mismatched_metadata(self):
        for field,value,expected in (
            ("Restrictions","trademark","additional_restrictions_review"),
            ("License","cc-by-nc-4.0","license_review_required"),
            ("LicenseUrl","https://example.invalid/","license_review_required"),
            ("Artist","","license_review_required")):
            raw=response()
            raw["query"]["pages"][0]["imageinfo"][0]["extmetadata"][field]={"value":value}
            self.assertEqual(self.qualify(raw)["licenseStatus"],expected)

    def test_wrong_file_redirect_and_remote_host_fail_closed(self):
        for field,value in (("canonicaltitle","File:Other.svg"),("mime","text/html"),
                            ("url","https://upload.wikimedia.org.evil.invalid/logo.svg"),
                            ("url","https://upload.wikimedia.org/wikipedia/commons/a/aa/Other.svg"),
                            ("sha1","not-a-digest"),("size",commons.MAX_BYTES+1),
                            ("width",0),("timestamp","2099-01-01T00:00:00Z")):
            raw=response()
            raw["query"]["pages"][0]["imageinfo"][0][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):
                self.qualify(raw)
        raw=response()
        raw["query"]["redirects"]=[{"from":"File:"+NAME,"to":"File:Other.svg"}]
        with self.assertRaises(ValueError):
            self.qualify(raw)

    def test_withdrawn_unlisted_or_revoked_reference_held(self):
        new=self.case.observe(self.state,entity(claim("Fixture.png"),revision=101))
        with self.assertRaises(ValueError):
            self.qualify(state=new)
        with self.assertRaises(ValueError):
            self.qualify(name="Unlisted.svg")
        from scripts import music_private_single_source_registry as single
        ss=single.revoke(self.case.ss,source="wikidata",identifier=self.case.key.split(":")[1])
        with self.assertRaises(ValueError):
            self.qualify(index=build(ss=ss,today=TODAY))

    def test_missing_page_and_ambiguous_response(self):
        for mutate in (lambda r:r.update(continue_={}),
                       lambda r:r["query"]["pages"][0].update(missing=True),
                       lambda r:r["query"]["pages"].append(copy.deepcopy(r["query"]["pages"][0]))):
            raw=response()
            mutate(raw)
            if "continue_" in raw:
                raw["continue"]=raw.pop("continue_")
            with self.assertRaises(ValueError):
                self.qualify(raw)
