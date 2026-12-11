"""Immutable native libreoffice quarterly fixtures; no optional runtime dependency.

Both archives are genuine, unmodified XLS outputs from libreoffice 25.2.3.2,
with 21 rows (one header, 20 announcements, 18 unique events) each.
Only fixed, fictional data from the quarterly office audit scenario.
"""
import base64
import hashlib
import struct
from pathlib import Path
import unittest
import zlib

from scripts import ondes_mail_spreadsheet_office_audit as audit
from scripts import ondes_mail_spreadsheet_worker as worker
from scripts import ondes_mail_xls_cells as xls
from scripts import ondes_mail_xls_cfb as cfb
from scripts import ondes_mail_xls_preflight as biff

FIXTURE=Path(__file__).parent/"fixtures"/"ondes_mail_office"/"libreoffice-25.2.3.2-trimestre-go-po.xls.zlib.b64"
GO="grossesondes"
PO="ptitesondes"


class NativeQuarterlyLibreOfficeXLSTests(unittest.TestCase):
    CASES=(
        (GO,0,8704,8,180,"51ce8efa00e325258e1490847ce9b312eb2a3718c1daaeb8a01e7f968c64d67e"),
        (PO,8704,9216,9,200,"2057e63cea75ae66beff9ab2fdf927c48e3d0ad9bf19c4be8b100b864a0b1bbe"),
    )

    def archives(self):
        encoded=b"".join(FIXTURE.read_bytes().split())
        self.assertEqual(len(encoded),3884)
        self.assertEqual(hashlib.sha256(encoded).hexdigest(),
                         "3f2b1f4502fb1976007e865b1f304684f5cb0268e3f4057d3d32eb5ae47d8935")
        raw=zlib.decompress(base64.b64decode(encoded,validate=True))
        self.assertEqual(len(raw),17920)
        for app,offset,size,width,proofs,digest in self.CASES:
            data=raw[offset:offset+size]
            self.assertEqual(len(data),size)
            self.assertEqual(hashlib.sha256(data).hexdigest(),digest)
            yield app,data,width,proofs

    def test_native_quarterly_integrity_and_exact_parity(self):
        for app,data,width,proofs in self.archives():
            with self.subTest(app=app):
                self.assertEqual(data[:8],bytes.fromhex("d0cf11e0a1b11ae1"))
                stream,storage=cfb.workbook_bytes(data)
                size,digest,records=(
                    (4870,"04a29f610ad47fb719beabaa0f0aaeaf129cdc87f8f363e125f234fd843309c7",288)
                    if app==GO else
                    (5227,"86f671bf8b4376c2fa2c55de0d21a62ba8efe72c45d324da6b628cd0c942d098",310))
                self.assertEqual((len(stream),storage),(size,"regular"))
                self.assertEqual(hashlib.sha256(stream).hexdigest(),digest)
                facts=biff.stream_preflight(stream)
                self.assertEqual((facts["sheetCount"],facts["recordCount"]),(1,records))
                self.assertFalse(facts["publicationAllowed"])
                typed=xls.read(data)
                self.assertEqual(typed["classification"],"private_typed_cell_research",
                                 typed["quarantineReason"])
                self.assertEqual(len(typed["sheets"]),1)
                cells=typed["sheets"][0]["cells"]
                expected=[(i,j,value) for i,row in enumerate(audit.QUARTERLY[app],1)
                          for j,value in enumerate(row,1)]
                self.assertEqual(len(expected),21*width)
                self.assertEqual([(c["row"],c["column"],c["value"]) for c in cells],expected)
                self.assertEqual([(c["row"],c["column"],c["value"]) for c in cells
                                  if c["kind"]=="date"],
                                 [(i,2,row[1]) for i,row in enumerate(audit.QUARTERLY[app][1:],2)])
                self.assertFalse(typed["publicationAllowed"])
                result=audit.compare(data,"xls",app,scenario="trimestre")
                self.assertEqual(result["status"],"matched",result)
                self.assertEqual((result["claims"],result["fieldProofs"]),(18,proofs))
                self.assertFalse(result["publicationAllowed"])

    def test_mixed_storage_does_not_relax_graph_or_auxiliary_guards(self):
        for app,data,_,_ in self.archives():
            directory=(struct.unpack_from("<I",data,48)[0]+1)*512
            root_sector,root_size=struct.unpack_from("<IQ",data,directory+116)
            workbook_sector,workbook_size=struct.unpack_from("<IQ",data,directory+244)
            mini_sector=struct.unpack_from("<I",data,60)[0]
            self.assertEqual(root_size,512)
            self.assertGreaterEqual(workbook_size,4096)
            variants=(
                (directory+116,"<I",workbook_sector),
                (directory+120,"<Q",576),
                (60,"<I",workbook_sector),
                (directory+244,"<I",root_sector),
                (directory+248,"<Q",4095),
                ((mini_sector+1)*512,"<I",2),
                ((root_sector+1)*512,"<B",data[(root_sector+1)*512]^1),
                ((workbook_sector+1)*512+workbook_size,"<B",1),
            )
            for offset,fmt,value in variants:
                with self.subTest(app=app,offset=offset):
                    bad=bytearray(data)
                    struct.pack_into(fmt,bad,offset,value)
                    with self.assertRaises(biff.Held):
                        cfb.workbook_bytes(bytes(bad))

    def test_native_quarterly_worker_scope_and_no_payload(self):
        for app,data,_,proofs in self.archives():
            with self.subTest(app=app):
                mode="spreadsheet:xls:"+app+":discovery"
                raw=worker.encode(worker.research(mode,data))
                report=worker.validate(raw,mode,data)
                self.assertEqual(report["status"],"review",report["reason"])
                self.assertEqual((report["claims"],report["fieldProofs"]),(18,proofs))
                self.assertFalse(report["publicationAllowed"])
                for value in ("Fixture Alpha","Conte fictif","Salle A","Ville A"):
                    self.assertNotIn(value,raw)
                other=PO if app==GO else GO
                wrong=worker.research("spreadsheet:xls:"+other+":discovery",data)
                self.assertEqual(wrong["status"],"held")
                self.assertEqual((wrong["claims"],wrong["fieldProofs"]),(0,0))
                self.assertIsNone(wrong["extractionDigest"])
                self.assertFalse(wrong["publicationAllowed"])
                self.assertEqual(audit.compare(data,"xls",other,scenario="trimestre")["status"],"held")
