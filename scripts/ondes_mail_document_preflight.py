"""Explicit native sandbox preflight. Synthetic fixtures only, no IMAP.

Run on the intended dedicated clean Linux worker with system dependencies:
  python3 -m scripts.ondes_mail_document_preflight
A nonzero exit is a blocker; a pass is necessary, not production approval.
No package install, no network, no host fallback, no document output logs.
"""
import io
import json

from scripts import ondes_mail_documents as docs


def pdf_fixture(pages=1,*,javascript=False):
    """Minimal deterministic PDF containing only synthetic printed text.

    The JavaScript fixture contains an empty action, solely to check refusal.
    No script execution is requested. No external files or links.
    """
    if type(pages) is not int or not 1<=pages<=7:
        raise ValueError("fixture_pages")
    page_ids=[4+2*i for i in range(pages)]
    action=b" /OpenAction << /S /JavaScript /JS () >>" if javascript else b""
    objects=[b"<< /Type /Catalog /Pages 2 0 R"+action+b" >>",
             b"<< /Type /Pages /Count "+str(pages).encode()+b" /Kids ["+
             b" ".join(f"{n} 0 R".encode() for n in page_ids)+b"] >>",
             b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    stream=b"BT /F1 20 Tf 40 700 Td (Concert metal 2027-05-01) Tj ET\n"
    for n in page_ids:
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {n+1} 0 R >>".encode())
        objects.append(b"<< /Length "+str(len(stream)).encode()+b" >>\nstream\n"+stream+b"endstream")
    output=bytearray(b"%PDF-1.7\n")
    offsets=[0]
    for i,body in enumerate(objects,1):
        offsets.append(len(output))
        output.extend(f"{i} 0 obj\n".encode()+body+b"\nendobj\n")
    xref=len(output)
    output.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for position in offsets[1:]:
        output.extend(f"{position:010d} 00000 n \n".encode())
    output.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(output)


def image_fixture(fmt):
    from PIL import Image,ImageDraw,ImageFont
    font="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    image=Image.new("RGB",(1400,300),"white")
    draw=ImageDraw.Draw(image)
    draw.text((40,30),"CONCERT METAL",font=ImageFont.truetype(font,80),fill="black")
    draw.text((40,140),"2027-05-01",font=ImageFont.truetype(font,65),fill="black")
    with io.BytesIO() as output:
        image.save(output,format=fmt)
        return output.getvalue()


def too_wide_png():
    from PIL import Image
    with io.BytesIO() as output:
        Image.new("RGB",(6001,2),"white").save(output,format="PNG")
        return output.getvalue()


def accepted(mime,data):
    result=docs.analyze(mime,data,"grossesondes")
    return (result["classification"]=="attachment_review" and result["documentAnalyzed"]
            and result["dates"]==["2027-05-01"] and not result["publicationAllowed"]
            and not result["senderAuthenticated"] and not result["publicUseVerified"])


def refused(mime,data):
    result=docs.analyze(mime,data,"grossesondes")
    return (result["classification"]=="quarantined" and not result["documentAnalyzed"]
            and not result["publicationAllowed"] and not result["dates"])


def run():
    report={"schema":"ondes.mail.document.native-preflight.v1","syntheticOnly":True,
            "status":"blocked","checks":{},"productionReady":False}
    try:
        # Abort before native parsers when the actual namespace/mount
        # probe cannot execute or fails any runtime guard.
        report["checks"]["isolation"]=docs.isolation_probe() is True
    except Exception:
        report["checks"]["isolation"]=False
    if not report["checks"]["isolation"]:
        return report
    cases={
        "pdf_text":lambda:accepted("application/pdf",pdf_fixture()),
        "pdf_page_limit":lambda:refused("application/pdf",pdf_fixture(7)),
        "pdf_javascript_held":lambda:refused("application/pdf",pdf_fixture(javascript=True)),
        "malformed_pdf":lambda:refused("application/pdf",b"%PDF-1.7\ninvalid fixture"),
        "png_ocr":lambda:accepted("image/png",image_fixture("PNG")),
        "jpeg_ocr":lambda:accepted("image/jpeg",image_fixture("JPEG")),
        "webp_ocr":lambda:accepted("image/webp",image_fixture("WEBP")),
        "raster_dimensions":lambda:refused("image/png",too_wide_png()),
        "malformed_png":lambda:refused("image/png",b"\x89PNG\r\n\x1a\ninvalid fixture"),
    }
    for name,test in cases.items():
        try:
            report["checks"][name]=test() is True
        except Exception:
            report["checks"][name]=False
    if all(report["checks"].values()):
        report["status"]="passed"
    return report


def main():
    report=run()
    print(json.dumps(report,sort_keys=True))
    return 0 if report["status"]=="passed" else 1


if __name__=="__main__":
    raise SystemExit(main())
