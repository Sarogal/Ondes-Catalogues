"""Geometry review using synthetic OCR words only, no native parser."""
import json
import unittest
from unittest.mock import patch, Mock, MagicMock

from scripts import ondes_mail_ocr_geometry as geo
from scripts import ondes_mail_documents as docs
from scripts import ondes_mail_document_worker as worker
from scripts import ondes_mail_mime_pipeline as pipeline
from test_ondes_mail_mime_pipeline import message, attach, PNG, GO, PO, KEY


def word(text,x,y,w=30,h=20,confidence=95):
    return {"text":text,"confidence":confidence,"box":[x,y,w,h],"review_only":True}


def row(parts,y=10,x=10,gap=5):
    out=[]
    for text in parts:
        w=max(12,len(text)*8)
        out.append(word(text,x,y,w))
        x+=w+gap
    return out


def payload(words):
    return {"schema":geo.SCHEMA,"width":1000,"height":500,"words":words}


def pair(day="2027-05-01",artist="FixtureAlpha",y=10):
    return row(["Date",":",day,"|","Artistes",":",artist],y)


class GeometryTests(unittest.TestCase):
    def test_explicit_same_segment_pair_and_order(self):
        value=payload(list(reversed(pair()+pair("2027-05-03","FixtureBeta",60))))
        result=geo.analyze(value,GO)
        self.assertEqual(result["explicitPairReviewCount"],2)
        self.assertEqual(result["segmentCount"],2)
        self.assertEqual(geo.analyze(value,PO)["explicitPairReviewCount"],0)

    def test_no_pair_from_adjacent_columns_or_rows(self):
        for words in (row(["Date",":","2027-05-01","|"])+row(["Artistes",":","FixtureAlpha"],x=700),
                      row(["Date",":","2027-05-01","|"])+row(["Artistes",":","FixtureAlpha"],y=60),
                      row(["2027-05-01","FixtureAlpha"])):
            self.assertEqual(geo.analyze(payload(words),GO)["explicitPairReviewCount"],0)

    def test_confidence_and_explicit_year(self):
        words=pair()
        words[-1]["confidence"]=84
        self.assertEqual(geo.analyze(payload(words),GO)["explicitPairReviewCount"],0)
        self.assertEqual(geo.analyze(payload(pair("1er mai")),GO)["explicitPairReviewCount"],0)
        words[-1]["confidence"]=59
        with self.assertRaises(ValueError):
            geo.analyze(payload(words),GO)

    def test_malformed_dimensions_boxes_duplicate_and_nan(self):
        for words in ([word("x",990,10,30)],[word("x",1,1,0)],
                      [word("x",1,1),word("y",1,1)],
                      [word("x",1,1,confidence=float("nan"))],
                      [word("x\u202e",1,1)]):
            with self.assertRaises(ValueError):
                geo.analyze(payload(words),GO)
        with self.assertRaises(ValueError):
            geo.decode('{"schema":"x","schema":"y"}')

    def test_ambiguous_vertical_or_horizontal_overlap_held(self):
        for words in ([word("x",1,1),word("y",60,18)],
                      [word("x",1,1),word("y",10,1)]):
            with self.assertRaises(ValueError):
                geo.analyze(payload(words),GO)

    def test_no_names_or_geometry_in_document_report(self):
        value=payload(row(["Concert","metal"],100)+pair())
        result=docs.analyze("image/png",PNG,GO,reader=lambda *_:value)
        self.assertEqual(result["ocrExplicitPairReviewCount"],1)
        self.assertEqual(result["structuredResearchCount"],0)
        self.assertEqual(result["dates"],["2027-05-01"])
        self.assertNotIn("FixtureAlpha",repr(result))
        self.assertNotIn("box",repr(result))
        self.assertFalse(result["publicationAllowed"])

    def test_restrictions_and_privacy_erase_metrics(self):
        for words in (pair()+row(["Sous","embargo"],100),
                      pair()+row(["press@example.invalid"],100)):
            result=docs.analyze("image/png",PNG,GO,reader=lambda *_:payload(words))
            self.assertEqual(result["classification"],"quarantined")
            self.assertEqual(result["ocrExplicitPairReviewCount"],0)
            self.assertEqual(result["dates"],[])

    def test_native_image_result_requires_geometry_json(self):
        value=payload(pair())
        with patch.object(docs,"sandbox_output",return_value=json.dumps(value)):
            self.assertEqual(docs.isolated_text("image/png",PNG),value)
        with patch.object(docs,"sandbox_output",return_value="plain text"):
            with self.assertRaises(ValueError):
                docs.isolated_text("image/png",PNG)

    def test_worker_emits_geometry_not_flat_text(self):
        from pathlib import Path
        import tempfile
        from types import ModuleType
        with tempfile.TemporaryDirectory() as folder:
            original=Path(folder)/"input"
            original.write_bytes(PNG)
            def normalize(mime,body,target):
                target.write_bytes(b"synthetic normalized raster")
            fake=Mock()
            fake.normalized_image=Mock(side_effect=normalize)
            fake.parse_tsv.return_value=pair()
            image=MagicMock()
            image.open.return_value.__enter__.return_value.size=(1000,500)
            pil=ModuleType("PIL")
            pil.Image=image
            with patch.object(worker,"INPUT",str(original)), \
                 patch.dict(worker.sys.modules,{"grossesondes_official_poster_ocr":fake,"PIL":pil}), \
                 patch.object(worker,"command",return_value="fixture TSV"):
                value=json.loads(worker.raster_text("image/png",folder))
            self.assertEqual(value,payload(pair()))
            fake.normalized_image.assert_called_once_with("image/png",PNG,Path(folder)/"normalized.png")
            image.open.assert_called_once_with(Path(folder)/"normalized.png")
            fake.parse_tsv.assert_called_once_with("fixture TSV")

    def test_mime_counts_only_single_image_and_late_embargo(self):
        msg=message()
        attach(msg,PNG,"image/png","poster.png")
        value=payload(pair())
        result=pipeline.analyze(msg.as_bytes(),GO,KEY,document_reader=lambda *_:value)
        self.assertEqual(result["ocrExplicitPairReviewCount"],1)
        self.assertEqual(result["documentStructuredCandidates"],0)
        self.assertEqual(result["structuredCandidates"],0)
        attach(msg,PNG+b"x","image/png","poster2.png")
        result=pipeline.analyze(msg.as_bytes(),GO,KEY,document_reader=lambda *_:value)
        self.assertEqual(result["ocrExplicitPairReviewCount"],0)
        reader=Mock(side_effect=[value,payload(row(["Sous","embargo"]))])
        result=pipeline.analyze(msg.as_bytes(),GO,KEY,document_reader=reader)
        self.assertEqual(result["classification"],"quarantined")
        self.assertEqual(result["ocrExplicitPairReviewCount"],0)
