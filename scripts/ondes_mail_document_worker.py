"""Native extraction worker. Run only inside the fixed document sandbox.

No mail or publisher imports, no credentials. Fixed arguments, bounded
resources, no shell. Output is transient untrusted text, never an approval.
"""
import os
from pathlib import Path
import re
import resource
import subprocess
import sys
import tempfile

MAX_OUTPUT=100_000
MAX_PAGES=6
INPUT="/work/input"
MIMES={"application/pdf","image/jpeg","image/png","image/webp"}


def limits():
    for name,value in (
        (resource.RLIMIT_AS,768*1024*1024),
        (resource.RLIMIT_CPU,25),
        (resource.RLIMIT_FSIZE,512*1024),
        (resource.RLIMIT_NOFILE,64),
        (resource.RLIMIT_CORE,0),
    ):
        resource.setrlimit(name,(value,value))
    os.umask(0o077)


def command(args,directory,filename,timeout):
    path=Path(directory)/filename
    with path.open("xb") as output:
        subprocess.run(args,stdin=subprocess.DEVNULL,stdout=output,
                       stderr=subprocess.DEVNULL,check=True,timeout=timeout,
                       shell=False,env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8",
                                        "OMP_THREAD_LIMIT":"1"})
    with path.open("rb") as handle:
        raw=handle.read(MAX_OUTPUT+1)
    if len(raw)>MAX_OUTPUT:
        raise ValueError("output_limit")
    return raw.decode("utf-8",errors="strict")


def pdf_text(directory):
    info=command(["/usr/bin/pdfinfo",INPUT],directory,"info",5)
    pages=re.findall(r"^Pages:\s+(\d+)\s*$",info,re.M)
    encrypted=re.findall(r"^Encrypted:\s+no\s*$",info,re.M)
    if len(pages)!=1 or not encrypted or not 1<=int(pages[0])<=MAX_PAGES:
        raise ValueError("pdf_held")
    return command(["/usr/bin/pdftotext","-enc","UTF-8","-f","1",
                    "-l",pages[0],INPUT,"-"],directory,"text",12)


def raster_text(mime,directory):
    # Reuse raster validation and TSV checks, never first-party provenance
    # or the festival OCR cache. One bounded local OCR pass.
    sys.path.insert(0,"/work/code")
    from grossesondes_official_poster_ocr import normalized_image, parse_tsv
    with open(INPUT,"rb") as handle:
        body=handle.read(512_001)
    if not 0<len(body)<=512_000:
        raise ValueError("image_size")
    image=Path(directory)/"normalized.png"
    normalized_image(mime,body,image)
    tsv=command(["/usr/bin/tesseract",str(image),"stdout","-l","fra+eng",
                 "--psm","11","tsv"],directory,"ocr",20)
    words=parse_tsv(tsv)
    if not words or any(w["confidence"]<60 for w in words):
        raise ValueError("ocr_uncertain")
    return " ".join(w["text"] for w in words)


def main():
    if len(sys.argv)!=2 or sys.argv[1] not in MIMES:
        return 1
    try:
        limits()
        with tempfile.TemporaryDirectory(dir="/tmp",prefix="work-") as directory:
            text=pdf_text(directory) if sys.argv[1]=="application/pdf" else raster_text(sys.argv[1],directory)
            raw=text.encode("utf-8")
            if not raw.strip() or len(raw)>MAX_OUTPUT:
                return 1
            sys.stdout.buffer.write(raw)
        return 0
    except Exception:
        return 1


if __name__=="__main__":
    raise SystemExit(main())
