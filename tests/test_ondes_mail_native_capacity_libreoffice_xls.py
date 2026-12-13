"""Immutable native Calc XLS capacity fixtures.

Four original LibreOffice 25.2.3.2 exports, with fixed fictional rows.
XZ compression is fixture transport only; never used to decode mail.
"""
import base64
import hashlib
import lzma
from pathlib import Path
import unittest

from scripts import ondes_mail_spreadsheet_capacity_audit as audit
from scripts import ondes_mail_spreadsheet_office_audit as office
from scripts import ondes_mail_xls_cfb as cfb
from scripts import ondes_mail_xls_preflight as biff

FIXTURE=Path(__file__).parent/"fixtures"/"ondes_mail_office"/"libreoffice-25.2.3.2-capacity-go-po.xls.xz.b64"
CASES=(
    ("semestre",audit.GO,11264,"2f16ab63c912aa7f721c8851ac89c2fe05ae61f1b1059c75c93c40090c019626",
     7510,"e24c33088ab72663db581dd9a1e883b45d99020f70daab2465b2e77ed1c27e82",468),
    ("semestre",audit.PO,11776,"da604219cab79e68ece4c098800c69f9b44f7b5e77117e598dab0ec35aac1ab8",
     8147,"8c97dc1f26d396bb578c0ea0c58ffe5a03b2e5e6931adbf018684d41248960ed",510),
    ("annee",audit.GO,16384,"01202d8f6fa2ef86fcbb704e5aa314d37ca0602f3c44aba90e609bebebe816f2",
     12790,"7cd86b20434b26cc8d55361f4151894c013402aa39842ec17b6732bf4134f993",828),
    ("annee",audit.PO,17920,"83274f89b08dbdb12aeeaf601cf905d369bbdb88700bec2f7f9b53e0cc71251b",
     13987,"ca7c45fc6e70607bccfdc4e6d4c6ef86ea6380439259c7f7c067830c04508431",910),
)


class NativeXLSCapacityTests(unittest.TestCase):
    def archives(self):
        encoded=b"".join(FIXTURE.read_bytes().split())
        self.assertEqual(len(encoded),4904)
        self.assertEqual(hashlib.sha256(encoded).hexdigest(),
                         "9840c192de5da519d3515a00387066c340f7d6d8ca4b76521d80a9d2b4edb1b4")
        # Fixed, authenticated test fixture, bounded output and dictionary.
        decoder=lzma.LZMADecompressor(format=lzma.FORMAT_XZ,memlimit=128*1024*1024)
        raw=decoder.decompress(base64.b64decode(encoded,validate=True),max_length=57345)
        self.assertEqual(len(raw),57344)
        self.assertTrue(decoder.eof)
        self.assertEqual(decoder.unused_data,b"")
        offset=0
        for scenario,app,size,digest,stream_size,stream_digest,records in CASES:
            data=raw[offset:offset+size]
            offset+=size
            self.assertEqual(len(data),size)
            self.assertEqual(hashlib.sha256(data).hexdigest(),digest)
            yield scenario,app,data,stream_size,stream_digest,records
        self.assertEqual(offset,len(raw))

    def test_native_xls_capacity_binary_integrity(self):
        for scenario,app,data,size,digest,records in self.archives():
            with self.subTest(scenario=scenario,app=app):
                stream,storage=cfb.workbook_bytes(data)
                self.assertEqual((len(stream),storage),(size,"regular"))
                self.assertEqual(hashlib.sha256(stream).hexdigest(),digest)
                facts=biff.stream_preflight(stream)
                self.assertEqual((facts["sheetCount"],facts["recordCount"]),(1,records))
                self.assertFalse(facts["publicationAllowed"])

    def test_native_xls_capacity_end_to_end(self):
        for scenario,app,data,_,_,_ in self.archives():
            with self.subTest(scenario=scenario,app=app):
                result=audit.check_case(data,scenario,app,"libreoffice","xls")
                self.assertEqual(result["status"],"matched",result)
                quarters=2 if scenario=="semestre" else 4
                self.assertEqual((result["claims"],result["fieldProofs"]),
                                 (18*quarters,(180 if app==audit.GO else 200)*quarters))
                self.assertEqual(result["sha256"],hashlib.sha256(data).hexdigest())
                self.assertFalse(result["publicationAllowed"])
                for private in ("Fixture Alpha","Conte fictif","Salle A","Ville A"):
                    self.assertNotIn(private,repr(result))
                other=audit.PO if app==audit.GO else audit.GO
                wrong=office.compare(data,"xls",other,scenario=scenario)
                self.assertEqual(wrong["status"],"held")
                self.assertEqual((wrong["claims"],wrong["fieldProofs"]),(0,0))
                self.assertFalse(wrong["publicationAllowed"])
