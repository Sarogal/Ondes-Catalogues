import tempfile
import unittest
from pathlib import Path
from radio_daily_v9_generator import encode,digest
from radio_production_collection_archive import archive,restore,NAMES,BOUND,MANIFEST

SHA="a"*64
CODE="b"*40
DAY="2026-11-28"

class ProductionCollectionArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.source=self.root/"source"
        self.source.mkdir()
        self.saved=self.root/"saved"
        self.out=self.root/"out"
        for name in NAMES:
            doc=dict(schemaVersion=1,publicationAllowed=False,scanDate=DAY)
            if name=="stream-evidence.json":
                doc["observationDate"]=doc.pop("scanDate")
            if name=="discovery-retry.json":
                doc["pending"]=[]
            if name in BOUND:
                doc["catalogBaselineSha256"]=SHA
            if name=="candidates.json":
                doc.update(source="Radio Browser",successfulPageCount=1)
            (self.source/name).write_bytes(encode(doc))
    def save(self):
        return archive(self.source,self.saved,sha=SHA,run_id=123,code_sha=CODE)
    def recover(self,**kw):
        args=dict(sha=SHA,day="2026-11-29",expected_run_id=123,expected_code_sha=CODE,
                  expected_manifest_sha=digest((self.saved/MANIFEST).read_bytes()))
        args.update(kw)
        return restore(self.saved,self.out,**args)
    def test_exact_roundtrip(self):
        self.assertEqual(self.save(),self.recover())
        self.assertEqual({p.name:p.read_bytes() for p in self.saved.iterdir()},
                         {p.name:p.read_bytes() for p in self.out.iterdir()})
    def test_mixed_baseline(self):
        p=self.source/BOUND[0]
        p.write_bytes(encode(dict(schemaVersion=1,publicationAllowed=False,scanDate=DAY,catalogBaselineSha256="c"*64)))
        with self.assertRaisesRegex(ValueError,"mixed"):
            self.save()
        self.assertFalse(self.saved.exists())
    def test_tampered_file(self):
        self.save()
        (self.saved/NAMES[0]).write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError,"digest"):
            self.recover()
        self.assertFalse(self.out.exists())
    def test_wrong_run(self):
        self.save()
        with self.assertRaisesRegex(ValueError,"incompatible"):
            self.recover(expected_run_id=456)
    def test_future_state(self):
        self.save()
        with self.assertRaisesRegex(ValueError,"incompatible"):
            self.recover(day="2026-11-27")
    def test_extra_file(self):
        self.save()
        (self.saved/"pointer.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError,"unexpected"):
            self.recover()
    def test_unapproved_manifest(self):
        self.save()
        with self.assertRaisesRegex(ValueError,"manifest digest"):
            self.recover(expected_manifest_sha="0"*64)

    def test_wrong_audio_date(self):
        (self.source/"stream-evidence.json").write_bytes(encode(dict(schemaVersion=1,publicationAllowed=False,scanDate=DAY)))
        with self.assertRaisesRegex(ValueError,"invalid observation binding"):
            self.save()
    def test_invalid_retry_state(self):
        (self.source/"discovery-retry.json").write_bytes(encode(dict(schemaVersion=1,publicationAllowed=False,scanDate=DAY,pending=[{}])))
        with self.assertRaises(ValueError):
            self.save()
