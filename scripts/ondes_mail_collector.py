"""Shared, inactive IMAP discovery core. No SMTP, publisher, or mail trust.

Only run on a trusted host with a persistent, private directory per mailbox.
No raw message, subject, sender address, URL or attachment is persisted.
Mail observations are discovery hints, never event or sender authorization.
"""
from contextlib import contextmanager
import fcntl
import email.policy
from email.parser import BytesParser
import hashlib
import hmac
import imaplib
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import stat
import time

from scripts import ondes_mail_content as content

ACCOUNTS = {
    "grossesondes": "contact@grosses-ondes.fr",
    "ptitesondes": "contact@ptitesondes.fr",
}
HOST = "mail.infomaniak.com"
PORT = 993
MAX_BYTES = 512_000
MAX_UID_SPAN = 200
MAX_MESSAGES = 40
MAX_UID = 2**32-1
MAX_TIMESTAMP = 4102444800
REVIEW_DELAY = 3600


class CollectorError(RuntimeError):
    """Fixed diagnostic only; callers must not log raw exceptions."""


def require(ok, code="invalid_input"):
    if not ok:
        raise CollectorError(code)


def fingerprint(key, app, purpose, raw):
    return hmac.new(key, app.encode()+b"\0"+purpose+b"\0"+raw,
                    hashlib.sha256).hexdigest()


def inspect(raw, app, key):
    """Conservative text/HTML research hints. No links opened or attachments decoded."""
    require(app in ACCOUNTS and isinstance(raw, bytes) and 0 < len(raw) <= MAX_BYTES)
    message = BytesParser(policy=email.policy.default).parsebytes(raw)
    sender = message["From"]
    addresses = getattr(sender, "addresses", ())
    sender_id = None
    if len(addresses) == 1 and not getattr(sender, "defects", ()):
        address = addresses[0].addr_spec
        if "@" in address and len(address) <= 320:
            sender_id = fingerprint(key, app, b"sender", address.casefold().encode())
    hint = content.analyze(message,app)
    # Quarantined or irrelevant messages need no sender identifier.
    return {**hint,
            "senderFingerprint": sender_id if hint["classification"] in
                 ("discovery_hint","attachment_review") else None,
            "senderAuthenticated": False, "publicationAllowed": False}


class ImapSource:
    """Fixed TLS endpoint, read-only INBOX, UID-based bounded reads."""
    def __init__(self, app, password):
        require(app in ACCOUNTS and isinstance(password,str) and bool(password))
        self.conn = None
        try:
            self.conn = imaplib.IMAP4_SSL(HOST, PORT,
                        ssl_context=ssl.create_default_context(), timeout=30)
            self._ok(self.conn.login(ACCOUNTS[app], password))
            self._ok(self.conn.select("INBOX", readonly=True))
            self.uidvalidity = self._number("UIDVALIDITY")
            self.uidnext = self._number("UIDNEXT")
        except Exception:
            self.close()
            raise CollectorError("imap_connection_or_metadata_held") from None

    def close(self):
        if self.conn is not None:
            try:
                self.conn.logout()  # never CLOSE/EXPUNGE/STORE
            except Exception:
                pass
            self.conn = None

    @staticmethod
    def _ok(response):
        require(response[0] == "OK", "imap_command_held")
        return response[1]

    def _number(self, name):
        kind, data = self.conn.response(name)
        require(kind == name and isinstance(data,list) and len(data)==1
                and isinstance(data[0],bytes) and data[0].isdigit(), "imap_metadata_held")
        number = int(data[0])
        require(0 < number <= MAX_UID, "imap_metadata_held")
        return number

    def uids(self, first, last):
        require(0 < first <= last <= MAX_UID and last-first < MAX_UID_SPAN)
        data = self._ok(self.conn.uid("SEARCH", None, "UID", f"{first}:{last}"))
        require(len(data)==1 and isinstance(data[0],bytes), "imap_search_held")
        require(all(p.isdigit() for p in data[0].split()), "imap_search_held")
        found = [int(p) for p in data[0].split()]
        require(len(found)==len(set(found)) and all(first<=u<=last for u in found),
                "imap_search_held")
        return sorted(found)

    def read(self, uid):
        data = self._ok(self.conn.uid("FETCH", str(uid), "(UID RFC822.SIZE)"))
        require(len(data)==1 and isinstance(data[0],bytes), "imap_size_held")
        found = re.findall(rb"\bUID (\d+)\b", data[0])
        sizes = re.findall(rb"\bRFC822\.SIZE (\d+)\b", data[0])
        require(found == [str(uid).encode()] and len(sizes)==1, "imap_size_held")
        size = int(sizes[0])
        require(size > 0, "imap_size_held")
        if size > MAX_BYTES:
            return None
        # Partial literal request is a second bound, independent of reported size.
        data = self._ok(self.conn.uid("FETCH", str(uid),
                        f"(UID BODY.PEEK[]<0.{size}>)"))
        literals = [p for p in data if isinstance(p,tuple)]
        require(len(literals)==1 and len(literals[0])==2 and
                all(isinstance(p,bytes) for p in literals[0]), "imap_body_held")
        head, raw = literals[0]
        meta = b" ".join([head]+[p for p in data if isinstance(p,bytes)])
        require(re.findall(rb"\bUID (\d+)\b",meta)==[str(uid).encode()]
                and re.search(rb"BODY\[\]<0> \{\d+\}",head,re.I)
                and len(raw)==size, "imap_body_held")
        return raw


@contextmanager
def cycle_lock(state_path):
    """Linux local filesystem lock covering connection through durable commit.

    Never unlink the lock file: another process may already hold its inode.
    OS releases the lease on exit/crash. A future remote deployment must
    additionally serialize its durable state writers across hosts.
    """
    path = Path(state_path)
    parent = path.parent
    require(parent.is_dir() and not parent.is_symlink() and
            not (parent.stat().st_mode & 0o077), "private_directory_required")
    lock_path = path.with_name(path.name+".lock")
    fd = None
    try:
        fd = os.open(lock_path, os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW, 0o600)
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and not(info.st_mode & 0o077)
                and info.st_nlink==1, "private_lock_required")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise CollectorError("mail_cycle_busy") from None
        yield
    finally:
        if fd is not None:
            os.close(fd)


def open_state(path, app, key):
    """Private persistent SQLite, account and key bound. Never a public artifact."""
    require(app in ACCOUNTS and isinstance(key,bytes) and len(key)>=32)
    path = Path(path)
    parent = path.parent
    require(parent.is_dir() and not parent.is_symlink() and
            not (parent.stat().st_mode & 0o077), "private_directory_required")
    try:
        fd = os.open(path, os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW, 0o600)
        os.close(fd)
    except FileExistsError:
        pass
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and not(info.st_mode & 0o077)
            and info.st_nlink==1, "private_state_required")
    db = sqlite3.connect(path, timeout=5)
    try:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS epochs (epoch INTEGER PRIMARY KEY)")
        db.execute("CREATE TABLE IF NOT EXISTS observations (digest TEXT PRIMARY KEY, hint TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS receipts (epoch INTEGER NOT NULL, uid INTEGER NOT NULL, status TEXT NOT NULL, digest TEXT, PRIMARY KEY(epoch,uid))")
        db.execute("CREATE TABLE IF NOT EXISTS observation_retention (digest TEXT PRIMARY KEY, created INTEGER NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS receipt_retention (epoch INTEGER NOT NULL, uid INTEGER NOT NULL, created INTEGER NOT NULL, PRIMARY KEY(epoch,uid))")
        db.execute("CREATE TABLE IF NOT EXISTS mail_review_queue (digest TEXT PRIMARY KEY, created INTEGER NOT NULL, due INTEGER NOT NULL, attempts INTEGER NOT NULL, status TEXT NOT NULL, reason TEXT NOT NULL)")
        binding = fingerprint(key,app,b"state",b"v1")
        old = dict(db.execute("SELECT name,value FROM meta"))
        if not old:
            db.executemany("INSERT INTO meta VALUES (?,?)",
                           [("app",app),("binding",binding),("epoch","0"),("cursor","0")])
        else:
            require(set(old)=={"app","binding","epoch","cursor"} and old["app"]==app
                    and hmac.compare_digest(old["binding"],binding), "state_binding_mismatch")
        db.commit()
        return db
    except Exception:
        db.close()
        raise


def collect(source, db, app, key, *, bootstrap, observed_at=None):
    """One bounded transaction; errors roll back cursor and observations together.

    First use requires explicit 'history' or 'new_only'. On UIDVALIDITY change
    rescan from UID 1 and retain fingerprints. A new run can resume after any
    failure. The same persistent DB must be used for every run of a mailbox.
    """
    require(bootstrap in ("history","new_only") and app in ACCOUNTS
            and isinstance(key,bytes) and len(key)>=32)
    observed_at = int(time.time()) if observed_at is None else observed_at
    require(type(observed_at) is int and 0 <= observed_at <= MAX_TIMESTAMP-REVIEW_DELAY)
    report = dict(scanned=0, duplicates=0, discoveryHints=0, attachmentReview=0,
                  oversizedHeld=0, unclassified=0, ignored=0, quarantined=0,
                  uidValidityChanged=False,
                  publicationAllowed=False)
    try:
        db.execute("BEGIN IMMEDIATE")
        meta = dict(db.execute("SELECT name,value FROM meta"))
        require(meta.get("app")==app and hmac.compare_digest(meta.get("binding",""),
                fingerprint(key,app,b"state",b"v1")), "state_binding_mismatch")
        epoch,cursor = int(meta["epoch"]),int(meta["cursor"])
        current,next_uid = source.uidvalidity,source.uidnext
        require(type(current) is int and type(next_uid) is int and
                0<current<=MAX_UID and 0<next_uid<=MAX_UID and
                0<=epoch<=MAX_UID and 0<=cursor<=MAX_UID, "imap_metadata_held")
        if epoch==0:
            cursor = next_uid-1 if bootstrap=="new_only" else 0
        elif epoch!=current:
            report["uidValidityChanged"]=True
            # Reuse of an old epoch is unsafe: receipts must not be overwritten.
            require(not db.execute("SELECT 1 FROM epochs WHERE epoch=? LIMIT 1",
                                  (current,)).fetchone(), "imap_epoch_reused")
            cursor=0
        else:
            require(cursor<next_uid, "imap_uid_regressed")
        if epoch!=current:
            db.execute("INSERT INTO epochs VALUES (?)",(current,))
        last = min(next_uid-1,cursor+MAX_UID_SPAN)
        if last>cursor:
            found = source.uids(cursor+1,last)
            require(isinstance(found,list) and all(type(u) is int and cursor<u<=last for u in found)
                    and found==sorted(set(found)), "imap_search_held")
            for uid in found[:MAX_MESSAGES]:
                raw=source.read(uid)
                report["scanned"]+=1
                digest=None
                if raw is None:
                    status="oversized_held"
                    report["oversizedHeld"]+=1
                else:
                    require(isinstance(raw,bytes) and 0<len(raw)<=MAX_BYTES,"imap_body_held")
                    digest=fingerprint(key,app,b"message",raw)
                    if db.execute("SELECT 1 FROM observations WHERE digest=?",(digest,)).fetchone():
                        status="duplicate"
                        report["duplicates"]+=1
                    else:
                        hint=inspect(raw,app,key)
                        status=hint["classification"]
                        db.execute("INSERT INTO observations VALUES (?,?)",
                                   (digest,json.dumps(hint,sort_keys=True)))
                        db.execute("INSERT INTO observation_retention VALUES (?,?)",
                                   (digest,observed_at))
                        if status=="attachment_review":
                            db.execute("INSERT INTO mail_review_queue VALUES (?,?,?,0,'pending','attachment_review')",
                                       (digest,observed_at,observed_at+REVIEW_DELAY))
                        report[{"discovery_hint":"discoveryHints","attachment_review":"attachmentReview",
                                "unclassified":"unclassified","ignored":"ignored",
                                "quarantined":"quarantined"}[status]]+=1
                db.execute("INSERT INTO receipts VALUES (?,?,?,?)",(current,uid,status,digest))
                db.execute("INSERT INTO receipt_retention VALUES (?,?,?)",
                           (current,uid,observed_at))
                cursor=uid
            if len(found)<=MAX_MESSAGES:
                cursor=last  # gaps only after successful bounded search
        db.executemany("UPDATE meta SET value=? WHERE name=?",
                       [(str(current),"epoch"),(str(cursor),"cursor")])
        db.commit()
        return report
    except Exception:
        db.rollback()
        raise CollectorError("collection_held_no_checkpoint_advance") from None


def run(app, password, key, state_path, *, bootstrap):
    """Explicit invocation only, no scheduled entry point or writes to mail."""
    require(app in ACCOUNTS and bootstrap in ("history","new_only")
            and isinstance(key,bytes) and len(key)>=32)
    try:
        with cycle_lock(state_path):
            db=None
            source=None
            try:
                db=open_state(state_path,app,key)
                source=ImapSource(app,password)
                return collect(source,db,app,key,bootstrap=bootstrap)
            finally:
                if source is not None:
                    source.close()
                if db is not None:
                    db.close()
    except CollectorError as exc:
        if str(exc) == "mail_cycle_busy":
            raise CollectorError("mail_cycle_busy") from None
        raise CollectorError("mail_cycle_held") from None
    except Exception:
        raise CollectorError("mail_cycle_held") from None
