"""Native extraction worker. Run only inside the fixed document sandbox.

No mail or publisher imports, no credentials. Fixed arguments, bounded
resources, no shell. Output is transient untrusted text, never an approval.
"""
import json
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
NAMESPACES=("user","mnt","pid","net","ipc","uts")
TMPFS_BYTES=32*1024*1024
PROBE_TOKEN="ondes-document-isolation-probe-v1"
ENV_KEYS={"PATH","LANG","OMP_THREAD_LIMIT","ONDES_PARENT_NAMESPACES","PWD","LC_CTYPE"}
READONLY_PATHS=("/","/usr","/work/input","/work/code",
                "/work/code/ondes_mail_document_worker.py",
                "/work/code/grossesondes_official_poster_ocr.py",
                "/work/code/dns_pinned_https.py")


def isolation_checks():
    """Check observable runtime invariants before touching any native parser.

    This is defense in depth, not a proof of kernel/parser security.
    Bubblewrap must be a trusted executable in a dedicated clean runtime.
    """
    parent=os.environ.get("ONDES_PARENT_NAMESPACES","").split(",")
    if len(parent)!=len(NAMESPACES) or set(os.environ)-ENV_KEYS:
        raise ValueError("sandbox_environment_held")
    for name,outer in zip(NAMESPACES,parent):
        current=os.readlink("/proc/self/ns/"+name)
        if (not re.fullmatch(re.escape(name)+r":\[\d+\]",outer)
                or not re.fullmatch(re.escape(name)+r":\[\d+\]",current)
                or outer==current):
            raise ValueError("sandbox_namespace_held")
    status={}
    with open("/proc/self/status",encoding="ascii") as handle:
        for line in handle:
            if ":" in line:
                key,value=line.split(":",1)
                status[key]=value.strip()
    if (status.get("NoNewPrivs")!="1" or
            any(int(status.get(name,"1"),16)!=0 for name in ("CapEff","CapPrm","CapAmb"))):
        raise ValueError("sandbox_capability_held")
    if any(not (os.statvfs(path).f_flag & os.ST_RDONLY) for path in READONLY_PATHS):
        raise ValueError("sandbox_mount_held")
    tmp=os.statvfs("/tmp")
    if tmp.f_flag & os.ST_RDONLY or not 0<tmp.f_frsize*tmp.f_blocks<=TMPFS_BYTES:
        raise ValueError("sandbox_tmpfs_held")
    if any(os.path.exists(path) for path in ("/home","/root","/run","/mnt","/etc/passwd")):
        raise ValueError("sandbox_mount_held")
    with open("/proc/net/dev",encoding="ascii") as handle:
        interfaces={line.split(":",1)[0].strip() for line in handle if ":" in line}
    if interfaces!={"lo"}:
        raise ValueError("sandbox_network_held")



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
    javascript=re.findall(r"^JavaScript:\s+(\S+)\s*$",info,re.M)
    forms=re.findall(r"^Form:\s+(\S+)\s*$",info,re.M)
    if (len(pages)!=1 or len(encrypted)!=1 or not 1<=int(pages[0])<=MAX_PAGES
            or javascript!=["no"] or forms!=["none"]):
        raise ValueError("pdf_held")
    embedded=command(["/usr/bin/pdfdetach","-list",INPUT],directory,"embedded",5)
    if embedded.strip()!="0 embedded files":
        raise ValueError("pdf_held")
    # pdfinfo/pdfdetach are conservative indicators, not a complete PDF
    # sanitizer. Other hidden content/actions may still be present.
    text=command(["/usr/bin/pdftotext","-enc","UTF-8","-f","1",
                  "-l",pages[0],INPUT,"-"],directory,"text",12)
    # Poppler's default page separator is form feed. Never trust a
    # single-page interpretation if the independently counted pages
    # and extraction boundaries disagree, including empty pages.
    if text.count("\f")!=int(pages[0]) or not text.endswith("\f"):
        raise ValueError("pdf_page_binding_held")
    return text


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
    from PIL import Image
    with Image.open(image) as normalized:
        width,height=normalized.size
    return json.dumps({"schema":"ondes.mail.ocr-geometry.v1","width":width,
                       "height":height,"words":words},ensure_ascii=False,
                      allow_nan=False,separators=(",",":"))


def spreadsheet_mode(value):
    return bool(re.fullmatch(r"spreadsheet:(?:csv|xlsx|ods|xls):(?:grossesondes|ptitesondes):(?:discovery|changes)",value))


def spreadsheet_report(mode):
    # Imports only fixed files mounted read-only by the parent launcher.
    sys.path.insert(0,"/work/code")
    from scripts import ondes_mail_spreadsheet_worker as spreadsheet
    if mode not in spreadsheet.MODES or any(
            not (os.statvfs("/work/code/scripts/"+name).f_flag & os.ST_RDONLY)
            for name in spreadsheet.MODULE_FILES):
        raise ValueError("sandbox_mount_held")
    with open(INPUT,"rb") as handle:
        body=handle.read(spreadsheet.MAX_INPUT+1)
    report=spreadsheet.encode(spreadsheet.research(mode,body))
    if len(report)>spreadsheet.MAX_RESPONSE:
        raise ValueError("output_limit")
    return report


def main():
    if len(sys.argv)!=2 or (sys.argv[1] not in MIMES|{"--probe"} and
                           not spreadsheet_mode(sys.argv[1])):
        return 1
    try:
        limits()
        isolation_checks()
        if sys.argv[1]=="--probe":
            sys.stdout.write(PROBE_TOKEN)
            return 0
        if spreadsheet_mode(sys.argv[1]):
            sys.stdout.write(spreadsheet_report(sys.argv[1]))
            return 0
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
