"""Explicit native sandbox preflight. Synthetic fixtures only, no IMAP.

Run on the intended dedicated clean Linux worker with system dependencies:
  python3 -m scripts.ondes_mail_document_preflight
A nonzero exit is a blocker; a pass is necessary, not production approval.
No package install, no network, no host fallback, no document output logs.
"""
import io
import json

from scripts import ondes_mail_documents as docs
from scripts import ondes_mail_pdf_research as research
from scripts import ondes_mail_ocr_geometry as geometry

GO_LINES=("Type : Concert","Artistes : Fixture Metal","Date : 2027-05-01",
          "Salle : Fixture Venue","Commune : Fixture City")
PO_LINES=("Type : Sortie jeunesse","Titre : Fixture Conte","Date : 2027-05-01",
          "Lieu : Fixture Library","Commune : Fixture City")


def pdf_fixture(pages=1,*,javascript=False,lines=None):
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
    if lines is None:
        lines=("Concert metal 2027-05-01",)
    # Fixed, bounded ASCII synthetic lines only; never render mail here.
    if (type(lines) is not tuple or not 1<=len(lines)<=12 or
            any(type(line) is not str or not 0<len(line)<=70 or
                not line.isascii() or any(ord(c)<32 or ord(c)>126 or c in "()\\" for c in line)
                for line in lines)):
        raise ValueError("fixture_lines")
    stream=(b"BT /F1 16 Tf 40 700 Td 19 TL "+
            b" T* ".join(b"("+line.encode("ascii")+b") Tj" for line in lines)+b" ET\n")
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


def structured_pdf(app,lines,kind,field,expected):
    """Real isolated text twice, exact page and named field fidelity.
    
    Never expose the extraction; a matching fixture is not a proof of
    visible PDF layout or arbitrary document correctness.
    """
    data=pdf_fixture(lines=lines)
    first=docs.isolated_text("application/pdf",data)
    second=docs.isolated_text("application/pdf",data)
    if type(first) is not str or first!=second or first.count("\f")!=1 or not first.endswith("\f"):
        return False
    parsed=research.analyze(first,app)
    rows=parsed["events"]
    return (parsed["classification"]=="structured_research" and len(rows)==1
            and rows[0]["kind"]==kind and rows[0]["date"]=="2027-05-01"
            and rows[0]["city"]=="Fixture City" and rows[0][field]==expected
            and all(rows[0][k] is False for k in ("publicationAllowed","senderAuthenticated",
                                                  "eventIdentityVerified","publicUseVerified")))


def multipage_boundary():
    data=pdf_fixture(2,lines=GO_LINES)
    raw=docs.isolated_text("application/pdf",data)
    if type(raw) is not str or raw.count("\f")!=2 or not raw.endswith("\f"):
        return False
    result=research.analyze(raw,"grossesondes")
    return (result["classification"]=="quarantined" and result["events"]==[]
            and result["quarantineReason"]=="pdf_page_binding_held")


def restricted_pdf():
    result=docs.analyze("application/pdf",pdf_fixture(lines=GO_LINES+("Sous embargo",)),
                        "grossesondes")
    return (result["classification"]=="quarantined" and result["quarantineReason"]=="restricted_notice"
            and result["dates"]==[] and result["times"]==[]
            and result["structuredResearchCount"]==0 and result["publicationAllowed"] is False)


def raster_geometry():
    raw=docs.isolated_text("image/png",image_fixture("PNG"))
    words=geometry.validated(raw)
    result=geometry.analyze(raw,"grossesondes")
    # Verify the real geometry contract, not just flat date hints.
    return (raw["width"]==1400 and raw["height"]==300 and len(words)>=3
            and result["wordCount"]==len(words) and result["segmentCount"]>=2
            and result["explicitPairReviewCount"]==0
            and any("2027-05-01" in line for line in result["segments"]))


def run():
    report={"schema":"ondes.mail.document.native-preflight.v2","syntheticOnly":True,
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
        "pdf_structured_go_exact":lambda:structured_pdf("grossesondes",GO_LINES,"concert",
                                                        "artists",["Fixture Metal"]),
        "pdf_structured_po_exact":lambda:structured_pdf("ptitesondes",PO_LINES,"outing",
                                                        "title","Fixture Conte"),
        "pdf_multipage_boundary_held":multipage_boundary,
        "pdf_restricted_notice_held":restricted_pdf,
        "png_geometry":raster_geometry,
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
