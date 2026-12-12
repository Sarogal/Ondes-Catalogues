"""Document intake prototype. Explicit standalone use; not called by IMAP.

Native parsers must execute in an isolated Linux worker. No host fallback.
All returned fields are review hints, never authorization. No content logs.
"""
import os
from pathlib import Path
import re
import subprocess
import tempfile

from scripts import ondes_mail_content as content
from scripts import ondes_mail_pdf_research as pdf_research
from scripts import ondes_mail_ocr_geometry as geometry
from scripts import ondes_mail_event_blocks as blocks
from scripts import ondes_mail_spreadsheet_worker as spreadsheet

MAX_BYTES=512_000  # same cap as current message transport
MAX_OUTPUT=100_000
TIMEOUT=40
TMPFS_BYTES=32*1024*1024
NAMESPACES=("user","mnt","pid","net","ipc","uts")
PROBE_TOKEN="ondes-document-isolation-probe-v1"
SUPPORTED={"application/pdf","image/jpeg","image/png","image/webp"}
ROOT=Path(__file__).resolve().parents[1]
WORKER_FILES=(
    "scripts/ondes_mail_document_worker.py",
    "scripts/grossesondes_official_poster_ocr.py",
    "festival-automation/dns_pinned_https.py",
)


def signature_matches(mime,body):
    if not isinstance(body,bytes) or not 0<len(body)<=MAX_BYTES:
        return False
    if mime=="application/pdf":
        return bool(re.match(rb"%PDF-[12]\.[0-9](?:\r|\n)",body))
    if mime=="image/jpeg":
        return body.startswith(b"\xff\xd8\xff")
    if mime=="image/png":
        return body.startswith(b"\x89PNG\r\n\x1a\n")
    if mime=="image/webp":
        return (len(body)>=12 and body[:4]==b"RIFF" and body[8:12]==b"WEBP"
                and int.from_bytes(body[4:8],"little")==len(body)-8)
    return False


def sandbox_command(input_path,mime):
    """Fixed mount allowlist. No home, repo tree, credentials or network."""
    if mime not in SUPPORTED|{"--probe"}|spreadsheet.MODES:
        raise ValueError("unsupported_document")
    namespaces=",".join(os.readlink("/proc/self/ns/"+name) for name in NAMESPACES)
    cmd=["/usr/bin/bwrap","--unshare-all","--unshare-user","--disable-userns",
         "--die-with-parent","--new-session",
         "--cap-drop","ALL","--clearenv","--setenv","PATH","/usr/bin:/bin",
         "--setenv","LANG","C.UTF-8","--setenv","OMP_THREAD_LIMIT","1",
         "--setenv","ONDES_PARENT_NAMESPACES",namespaces,
         "--ro-bind","/usr","/usr",
         "--ro-bind-try","/lib","/lib","--ro-bind-try","/lib64","/lib64",
         "--ro-bind-try","/bin","/bin","--ro-bind-try","/etc/fonts","/etc/fonts",
         "--proc","/proc","--dev","/dev","--size",str(TMPFS_BYTES),"--tmpfs","/tmp",
         "--dir","/work","--dir","/work/code",
         "--ro-bind",str(input_path),"/work/input"]
    for path in WORKER_FILES:
        cmd.extend(["--ro-bind",str(ROOT/path),"/work/code/"+Path(path).name])
    if mime in spreadsheet.MODES:
        cmd.extend(["--dir","/work/code/scripts"])
        for name in spreadsheet.MODULE_FILES:
            cmd.extend(["--ro-bind",str(ROOT/"scripts"/name),"/work/code/scripts/"+name])
    return cmd+["--remount-ro","/","--chdir","/work","/usr/bin/python3","-I",
                "/work/code/ondes_mail_document_worker.py",mime]


def sandbox_output(mode,body):
    """Fixed worker launcher, no shell or host parser fallback."""
    if mode not in SUPPORTED|{"--probe"}|spreadsheet.MODES:
        raise ValueError("unsupported_document")
    if not Path("/usr/bin/bwrap").is_file():
        raise ValueError("sandbox_unavailable")
    try:
        with tempfile.TemporaryDirectory(prefix="ondes-doc-") as directory:
            path=Path(directory)/"input"
            path.write_bytes(body)
            path.chmod(0o600)
            out=Path(directory)/"result"
            with out.open("xb") as handle:
                completed=subprocess.run(sandbox_command(path,mode),
                    stdin=subprocess.DEVNULL,stdout=handle,stderr=subprocess.DEVNULL,
                    env={"PATH":"/usr/bin:/bin"},timeout=TIMEOUT,check=False,
                    shell=False)
            if completed.returncode!=0 or not 0<out.stat().st_size<=MAX_OUTPUT:
                raise ValueError("document_worker_held")
            with out.open("rb") as handle:
                data=handle.read(MAX_OUTPUT+1)
            if len(data)>MAX_OUTPUT:
                raise ValueError("document_worker_held")
            return data.decode("utf-8",errors="strict")
    except (OSError,ValueError,UnicodeError,subprocess.SubprocessError):
        raise ValueError("document_worker_held") from None


def isolation_probe():
    """Execute the very same sandbox and worker guards using only a fixture."""
    if sandbox_output("--probe",b"ondes synthetic isolation fixture")!=PROBE_TOKEN:
        raise ValueError("sandbox_probe_held")
    return True


def isolated_text(mime,body):
    """Refuse absent or failed isolation, never run native parser on host.

    Worker checks actual namespace separation, capabilities, mount flags,
    temporary filesystem size and network interfaces before extraction.
    Deployment image and real native-parser tests still need certification.
    """
    if not signature_matches(mime,body):
        raise ValueError("document_signature")
    raw=sandbox_output(mime,body)
    return raw if mime=="application/pdf" else geometry.decode(raw)


def analyze(mime,body,app,*,reader=isolated_text):
    """No document text or filenames returned or persisted.

    Read-only prototype, all results held for subsequent evidence qualification.
    Reader injection is for synthetic offline tests only.
    """
    result={"classification":"attachment_review","documentKind":None,
            "dates":[],"times":[],"quarantineReason":None,"structuredResearchCount":0,"ocrExplicitPairReviewCount":0,
            "documentAnalyzed":False,"publicUseVerified":False,
            "senderAuthenticated":False,"publicationAllowed":False}
    def held(reason,analyzed=False):
        return {**result,"classification":"quarantined","quarantineReason":reason,
                "documentAnalyzed":analyzed}
    if app not in content.KEYWORDS or mime not in SUPPORTED:
        return held("unsupported_document")
    result["documentKind"]="pdf" if mime=="application/pdf" else "image"
    if not signature_matches(mime,body):
        return held("document_signature_or_size")
    try:
        raw=reader(mime,body)
        spatial=None
        if mime!="application/pdf" and type(raw) is dict:
            try:
                spatial=geometry.analyze(raw,app)
            except blocks.Held as exc:
                return held(str(exc),True)
            text=content.folded(spatial["safetyText"])
        else:
            # Plain strings for raster are retained solely for old injected
            # fixtures; the native reader requires a geometry envelope.
            if not isinstance(raw,str) or not raw.strip() or len(raw)>MAX_OUTPUT:
                return held("document_text_unavailable")
            text=content.folded(raw)
        if content.RESTRICTED.search(text):
            return held("restricted_notice",True)
        if content.CHILD_PRIVATE.search(text):
            return held("child_privacy_risk",True)
        if content.CANCEL.search(text) or content.POSTPONE.search(text):
            return held("event_change_unverified",True)
        count=0
        if mime=="application/pdf":
            research=pdf_research.analyze(raw,app)
            if research["classification"]=="quarantined":
                return held(research["quarantineReason"],True)
            count=len(research["events"])
        pair_count=spatial["explicitPairReviewCount"] if spatial else 0
        if not re.search(content.KEYWORDS[app],text):
            return {**result,"documentAnalyzed":True,"structuredResearchCount":count,
                    "ocrExplicitPairReviewCount":pair_count}
        if spatial:
            dates=sorted({d for line in spatial["segments"] for d in content.date_hints(content.folded(line))})
            times=sorted({t for line in spatial["segments"] for t in content.time_hints(content.folded(line))})
            if len(dates)>content.MAX_DATES or len(times)>content.MAX_TIMES:
                return held("content_limit",True)
        else:
            dates=content.date_hints(text)
            times=content.time_hints(text)
        return {**result,"documentAnalyzed":True,"structuredResearchCount":count,
                "ocrExplicitPairReviewCount":pair_count,"dates":dates if dates else [],
                "times":times if dates else []}
    except Exception:
        return held("document_worker_held")
