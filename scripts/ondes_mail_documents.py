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

MAX_BYTES=512_000  # same cap as current message transport
MAX_OUTPUT=100_000
TIMEOUT=40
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
    cmd=["/usr/bin/bwrap","--unshare-all","--die-with-parent","--new-session",
         "--cap-drop","ALL","--clearenv","--setenv","PATH","/usr/bin:/bin",
         "--setenv","LANG","C.UTF-8","--setenv","OMP_THREAD_LIMIT","1",
         "--ro-bind","/usr","/usr",
         "--ro-bind-try","/lib","/lib","--ro-bind-try","/lib64","/lib64",
         "--ro-bind-try","/bin","/bin","--ro-bind-try","/etc/fonts","/etc/fonts",
         "--proc","/proc","--dev","/dev","--tmpfs","/tmp",
         "--dir","/work","--dir","/work/code",
         "--ro-bind",str(input_path),"/work/input"]
    for path in WORKER_FILES:
        cmd.extend(["--ro-bind",str(ROOT/path),"/work/code/"+Path(path).name])
    return cmd+["--chdir","/work","/usr/bin/python3","-I",
                "/work/code/ondes_mail_document_worker.py",mime]


def isolated_text(mime,body):
    """Prototype Linux sandbox; refuses unavailable isolation or parser errors.

    The deployment image and namespace enforcement must still be verified
    before processing any real mail. Files exist only in a private tempdir.
    """
    if not signature_matches(mime,body):
        raise ValueError("document_signature")
    if not Path("/usr/bin/bwrap").is_file():
        raise ValueError("sandbox_unavailable")
    try:
        with tempfile.TemporaryDirectory(prefix="ondes-doc-") as directory:
            path=Path(directory)/"input"
            path.write_bytes(body)
            path.chmod(0o600)
            out=Path(directory)/"result"
            with out.open("xb") as handle:
                completed=subprocess.run(sandbox_command(path,mime),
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


def analyze(mime,body,app,*,reader=isolated_text):
    """No document text or filenames returned or persisted.

    Read-only prototype, all results held for subsequent evidence qualification.
    Reader injection is for synthetic offline tests only.
    """
    result={"classification":"attachment_review","documentKind":None,
            "dates":[],"times":[],"quarantineReason":None,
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
        if not isinstance(raw,str) or not raw.strip() or len(raw)>MAX_OUTPUT:
            return held("document_text_unavailable")
        text=content.folded(raw)
        if content.RESTRICTED.search(text):
            return held("restricted_notice",True)
        if content.CHILD_PRIVATE.search(text):
            return held("child_privacy_risk",True)
        if content.CANCEL.search(text) or content.POSTPONE.search(text):
            return held("event_change_unverified",True)
        if not re.search(content.KEYWORDS[app],text):
            return {**result,"documentAnalyzed":True}
        dates=content.date_hints(text)
        times=content.time_hints(text)
        return {**result,"documentAnalyzed":True,"dates":dates if dates else [],
                "times":times if dates else []}
    except Exception:
        return held("document_worker_held")
