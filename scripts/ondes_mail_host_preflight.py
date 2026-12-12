"""Explicit host and scratch-storage preflight; synthetic data only.

No mailbox access, installations, real DNS, publication, service setup or
production state reads. A disposable directory is created under an explicit
private scratch root. Local crash tests do not establish reboot persistence,
backup recovery, independent service identities or deployment authorization.
"""
import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_dkim as dkim
from scripts import ondes_mail_dkim_preflight as crypto
from scripts import ondes_mail_document_preflight as documents
from scripts import ondes_mail_spreadsheet_preflight as spreadsheets

SCHEMA="ondes.mail.host-preflight.v2"
MIN_FREE=256*1024*1024
LOCAL_FS={"ext4","xfs","btrfs"}
BINARIES=("bwrap","pdfinfo","pdfdetach","pdftotext","tesseract","openssl")
ENV={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"}
LOCK_CHILD=r"""
import fcntl, os, sys
fd=os.open(sys.argv[1],os.O_RDWR|os.O_NOFOLLOW)
try:
    fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit(23)
sys.exit(24)
"""
CRASH_CHILD=r"""
import os, sqlite3, sys
db=sqlite3.connect(sys.argv[1],timeout=5)
db.execute("PRAGMA journal_mode=DELETE")
db.execute("PRAGMA synchronous=FULL")
db.execute("PRAGMA cache_size=4")
db.execute("PRAGMA cache_spill=ON")
db.execute("BEGIN IMMEDIATE")
db.execute("INSERT INTO fixture_probe VALUES (2)")
db.execute("CREATE TABLE fixture_uncommitted (payload BLOB)")
db.executemany("INSERT INTO fixture_uncommitted VALUES (?)",[(b"x"*8192,)]*64)
# Verify a real rollback journal exists before abrupt process exit.
if os.path.getsize(sys.argv[1]+"-journal")<=512:
    os._exit(38)
os._exit(37)
"""


def check(fn):
    try:
        return fn() is True
    except Exception:
        return False


def command(args,*,timeout=10):
    return subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL,env=ENV,timeout=timeout,
                          shell=False,check=False).returncode


def executable(name):
    path=Path("/usr/bin")/name
    return path.is_file() and os.access(path,os.X_OK)


def languages():
    result=subprocess.run(["/usr/bin/tesseract","--list-langs"],stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          env=ENV,timeout=10,check=True,shell=False)
    return len(result.stdout)<=65536 and {"fra","eng"}<=set(
        result.stdout.decode("utf-8").splitlines())


def dependency_checks():
    result={name:check(lambda name=name:executable(name)) for name in BINARIES}
    result["systemPillow"]=check(lambda:command(
        ["/usr/bin/python3","-I","-c","from PIL import Image; Image.new('L',(1,1))"])==0)
    result["dkimpyPinned"]=check(lambda:importlib.metadata.version("dkimpy")==dkim.VERSION)
    result["tesseractFrenchEnglish"]=check(languages) if result["tesseract"] else False
    result["fixtureFont"]=Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf").is_file()
    return result


def unescape_mount(value):
    return re.sub(r"\\([0-7]{3})",lambda m:chr(int(m.group(1),8)),value)


def filesystem(path):
    """Use the longest matching Linux mount; unknown/overlay is not durable."""
    candidates=[]
    with open("/proc/self/mountinfo",encoding="utf-8") as handle:
        for line in handle:
            first,sep,last=line.rstrip("\n").partition(" - ")
            if not sep:
                continue
            fields=first.split()
            fs=last.split()
            if len(fields)<6 or not fs:
                continue
            mount=Path(unescape_mount(fields[4]))
            if path==mount or mount in path.parents:
                candidates.append((len(mount.parts),fs[0]))
    if not candidates:
        return None
    depth=max(n for n,_ in candidates)
    kinds={kind for n,kind in candidates if n==depth}
    return next(iter(kinds)) if len(kinds)==1 else None


def private_root(value):
    path=Path(value)
    if not path.is_absolute():
        raise ValueError("scratch_root_held")
    # Reject indirect symlink components as well as an insecure leaf.
    if path.resolve(strict=True)!=path or any(p.is_symlink() for p in (path,*path.parents)):
        raise ValueError("scratch_root_held")
    info=path.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o077:
        raise ValueError("scratch_root_held")
    return path


def rejects_open(path,app,key):
    try:
        db=collector.open_state(path,app,key)
    except Exception:
        return True
    db.close()
    return False


def storage_probe(root):
    """Real local SQLite crash and OS file-lock tests on disposable data."""
    checks={"privateScratchRoot":False,"localFilesystemProfile":False,
            "freeSpaceProfile":False,"accountAndKeyBinding":False,
            "privateModes":False,"crossProcessLock":False,"lockReleased":False,
            "crashRollback":False,"reopenIntegrity":False,"directoryFsync":False}
    try:
        root=private_root(root)
        checks["privateScratchRoot"]=True
        checks["localFilesystemProfile"]=filesystem(root) in LOCAL_FS
        checks["freeSpaceProfile"]=shutil.disk_usage(root).free>=MIN_FREE
        if not checks["freeSpaceProfile"]:
            return checks
        with tempfile.TemporaryDirectory(prefix="ondes-host-fixture-",dir=root) as work:
            folder=Path(work)
            go=folder/"go.sqlite"
            po=folder/"po.sqlite"
            key=secrets.token_bytes(32)
            other=secrets.token_bytes(32)
            db=collector.open_state(go,"grossesondes",key)
            try:
                db.execute("CREATE TABLE fixture_probe (value INTEGER PRIMARY KEY)")
                db.execute("INSERT INTO fixture_probe VALUES (1)")
                db.commit()
            finally:
                db.close()
            db=collector.open_state(po,"ptitesondes",other)
            db.close()
            checks["privateModes"]=all(
                p.stat().st_uid==os.geteuid() and not p.stat().st_mode&0o077
                for p in (folder,go,po))
            checks["accountAndKeyBinding"]=(
                rejects_open(go,"ptitesondes",key) and
                rejects_open(go,"grossesondes",other) and
                rejects_open(po,"grossesondes",other))
            lock=str(go)+".lock"
            with collector.cycle_lock(go):
                checks["crossProcessLock"]=command(
                    [sys.executable,"-I","-c",LOCK_CHILD,lock])==23
                checks["privateModes"] &= not Path(lock).stat().st_mode&0o077
            checks["lockReleased"]=command(
                [sys.executable,"-I","-c",LOCK_CHILD,lock])==24
            crashed=command([sys.executable,"-I","-c",CRASH_CHILD,str(go)])==37
            db=collector.open_state(go,"grossesondes",key)
            try:
                checks["crashRollback"]=crashed and db.execute(
                    "SELECT value FROM fixture_probe ORDER BY value").fetchall()==[(1,)] and not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='fixture_uncommitted'").fetchall()
                checks["reopenIntegrity"]=db.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
            finally:
                db.close()
            fd=os.open(folder,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:
                os.fsync(fd)
                checks["directoryFsync"]=True
            finally:
                os.close(fd)
    except Exception:
        # Fixed report only; no path, key, exception or private content.
        pass
    return checks


def spreadsheet_passed():
    """Require the complete local sandbox campaign, not only a status label."""
    result=spreadsheets.run()
    if (type(result) is not dict or
            result.get("schema")!="ondes.mail.spreadsheet.native-preflight.v1" or
            result.get("status")!="passed" or
            any(result.get(k) is not True for k in
                ("syntheticOnly","hostCompatible","isolationProbePassed")) or
            any(result.get(k) is not False for k in
                ("productionReady","publicationAllowed")) or
            type(result.get("productionWrites")) is not int or
            result["productionWrites"]!=0 or
            any(type(result.get(k)) is not int or result[k]!=v
                for k,v in (("expectedModes",16),("passedModes",16),
                            ("expectedNativeCases",6),("passedNativeCases",6)))):
        return False
    expected={}
    for app in ("grossesondes","ptitesondes"):
        for kind in ("csv","xlsx","ods","xls"):
            for prefix in ("annual","changes"):
                expected[prefix+"_"+kind+"_"+app]={
                    "exact","repeat","wrongApplication","wrongPurpose","malformed"}
        for kind in ("xlsx","ods","xls"):
            expected["native_"+kind+"_"+app]={"exact","repeat"}
    checks=result.get("checks")
    return (type(checks) is dict and set(checks)==set(expected) and
            all(type(checks[name]) is dict and set(checks[name])==keys and
                all(value is True for value in checks[name].values())
                for name,keys in expected.items()))


def run(root,*,native=False):
    deps=dependency_checks()
    storage=storage_probe(root)
    host={"linux":sys.platform=="linux","nonRootServiceIdentity":os.geteuid()!=0,
          "namespaceInterfaces":all(Path("/proc/self/ns",n).exists()
               for n in ("user","mnt","pid","net","ipc","uts"))}
    native_checks={"documents":None,"dkim":None,"spreadsheets":None}
    if native:
        document_names=set(BINARIES)-{"openssl"}
        document_names.update({"systemPillow","tesseractFrenchEnglish","fixtureFont"})
        native_checks["documents"]=all(deps[n] for n in document_names) and check(
            lambda:documents.run()["status"]=="passed")
        native_checks["dkim"]=deps["dkimpyPinned"] and deps["openssl"] and check(
            lambda:crypto.run()["status"]=="passed")
        native_checks["spreadsheets"]=deps["bwrap"] and all(host.values()) and check(
            spreadsheet_passed)
    passed=all(deps.values()) and all(storage.values()) and all(host.values()) and all(
        value is True for value in native_checks.values())
    return {"schema":SCHEMA,"status":"local_checks_passed" if passed else "blocked",
            "host":host,"dependencies":deps,"storage":storage,"nativeChecks":native_checks,
            "rebootPersistenceVerified":False,"separateServiceIdentitiesVerified":False,
            "backupRestoreVerified":False,"trustedDnsVerified":False,
            "realMailAuthorized":False,"productionReady":False,"syntheticOnly":True}


def main():
    parser=argparse.ArgumentParser(description="Synthetic ONDES host preflight")
    parser.add_argument("--scratch-root",required=True)
    parser.add_argument("--native",action="store_true")
    args=parser.parse_args()
    result=run(args.scratch_root,native=args.native)
    print(json.dumps(result,sort_keys=True))
    return 0 if result["status"]=="local_checks_passed" else 1


if __name__=="__main__":
    raise SystemExit(main())
