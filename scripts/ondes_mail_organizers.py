"""Private organizer identity registry, offline development only.

No email-driven writes. The separate administrative caller must verify
identity independently. A registered address is not authenticated mail.
Local SQLite history is atomic, app/key-bound and MAC chained. This is
not protection against deletion, rollback or a compromised admin/key.
No real organizer data or registry file may be committed to Git.
"""
import datetime as dt
import hashlib
import hmac
import json
import re
from urllib.parse import urlsplit

from scripts import ondes_mail_collector as collector

SCHEMA="ondes.mail.organizer.identity.v1"
MAX_ORGANIZATIONS=2000
MAX_HISTORY=10000
MAX_ENTRY_BYTES=16000
ZERO="0"*64
HEX=re.compile(r"[0-9a-f]{64}")
ORG_ID=re.compile(r"[a-z0-9][a-z0-9-]{2,63}")
HOST=re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}")
LOCAL=re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_{}|~-]{1,64}")
TYPES={"grossesondes":{"promoter","venue","festival","association","public_body","press_agency"},
       "ptitesondes":{"library","theatre","venue","association","public_body","cultural_organizer","press_agency"}}
AREAS={"local","regional","national","international"}
METHODS={"official_site_contact","independent_legal_directory","verified_direct_contact"}
ACTIONS={"register","verify_identity","revoke"}
FIELDS={"id","name","aliases","officialSite","domains","addresses",
        "organizationType","geographicScope","officialSources"}
EVIDENCE_FIELDS={"method","referenceFingerprint","checkedAt"}
EVENT_FIELDS={"action","app","organization","organizationId","checkedAt","evidence"}


class RegistryError(ValueError):
    pass


def require(ok,code="registry_invalid"):
    if not ok:
        raise RegistryError(code)


def canonical(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"),
                      allow_nan=False).encode("ascii")


def check_day(value):
    require(isinstance(value,str) and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}",value)))
    try:
        require(dt.date.fromisoformat(value).isoformat()==value)
    except ValueError:
        raise RegistryError("registry_invalid") from None
    return value


def text(value):
    require(isinstance(value,str) and 0<len(value)<=200 and value==value.strip()
            and not any(ord(c)<32 or ord(c)==127 for c in value))
    return value


def host(value):
    require(isinstance(value,str) and len(value)<=253 and bool(HOST.fullmatch(value))
            and not value.endswith((".local",".internal",".localhost")))
    return value


def address(value):
    require(isinstance(value,str) and value.count("@")==1 and len(value)<=254)
    local,domain=value.split("@")
    require(bool(LOCAL.fullmatch(local)) and not local.startswith(".")
            and not local.endswith(".") and ".." not in local)
    return local+"@"+host(domain.lower())


def https(value):
    require(isinstance(value,str) and 0<len(value)<=400 and value.isascii()
            and not any(c.isspace() or ord(c)<32 for c in value)
            and "%" not in value and "\\" not in value)
    try:
        u=urlsplit(value)
        require(u.scheme=="https" and u.hostname==u.netloc and not u.query and not u.fragment)
        require(not any(p in {".",".."} for p in u.path.split("/")))
        host(u.hostname)
    except (ValueError,TypeError):
        raise RegistryError("registry_invalid") from None
    return value


def sequence(value,max_count,parse):
    require(isinstance(value,list) and len(value)<=max_count)
    items=[parse(v) for v in value]
    require(len(set(items))==len(items))
    return sorted(items)


def organization(value,app):
    require(app in TYPES and isinstance(value,dict) and set(value)==FIELDS)
    oid=value["id"]
    require(isinstance(oid,str) and bool(ORG_ID.fullmatch(oid)))
    domains=sequence(value["domains"],12,host)
    addresses=sequence(value["addresses"],32,address)
    require(bool(domains) and bool(addresses) and
            all(a.rsplit("@",1)[1] in domains for a in addresses))
    site=https(value["officialSite"])
    sources=sequence(value["officialSources"],16,https)
    require(urlsplit(site).hostname in domains and
            all(urlsplit(s).hostname in domains for s in sources))
    require(value["organizationType"] in TYPES[app] and value["geographicScope"] in AREAS)
    return {"id":oid,"name":text(value["name"]),"aliases":sequence(value["aliases"],16,text),
            "officialSite":site,"domains":domains,"addresses":addresses,
            "organizationType":value["organizationType"],
            "geographicScope":value["geographicScope"],"officialSources":sources}


def proof(value,day):
    require(isinstance(value,dict) and set(value)==EVIDENCE_FIELDS)
    require(value["method"] in METHODS and value["checkedAt"]==day
            and isinstance(value["referenceFingerprint"],str)
            and bool(HEX.fullmatch(value["referenceFingerprint"])))
    return dict(value)


def normalized_event(value,app):
    require(isinstance(value,dict) and set(value)==EVENT_FIELDS and value["app"]==app
            and value["action"] in ACTIONS)
    day=check_day(value["checkedAt"])
    oid=value["organizationId"]
    require(isinstance(oid,str) and bool(ORG_ID.fullmatch(oid)))
    action=value["action"]
    if action=="register":
        org=organization(value["organization"],app)
        require(org["id"]==oid and value["evidence"] is None)
        evidence=None
    elif action=="verify_identity":
        require(value["organization"] is None)
        org=None
        evidence=proof(value["evidence"],day)
    else:
        require(value["organization"] is None and value["evidence"] is None)
        org=evidence=None
    return {"action":action,"app":app,"organization":org,"organizationId":oid,
            "checkedAt":day,"evidence":evidence}


def apply(state,event):
    """Only level 0/1 and permanent revocation exist at this stage."""
    oid=event["organizationId"]
    action=event["action"]
    old=state.get(oid)
    if action=="register":
        require(old is None and len(state)<MAX_ORGANIZATIONS,"registry_conflict")
        org=event["organization"]
        occupied={a for other in state.values() for a in other["organization"]["addresses"]}
        require(not occupied.intersection(org["addresses"]),"registry_address_conflict")
        state[oid]={"organization":org,"identityLevel":0,"revoked":False,
                    "lastCheckedAt":event["checkedAt"]}
    else:
        require(old is not None and not old["revoked"]
                and event["checkedAt"]>=old["lastCheckedAt"],"registry_conflict")
        if action=="verify_identity":
            old["identityLevel"]=1
        else:
            old["identityLevel"]=0
            old["revoked"]=True
        old["lastCheckedAt"]=event["checkedAt"]


def mac(key,app,previous,payload):
    return hmac.new(key,b"ondes-organizer-v1\0"+app.encode()+b"\0"+
                    previous.encode()+b"\0"+payload,hashlib.sha256).hexdigest()


def binding(db,app,key):
    require(app in collector.ACCOUNTS and isinstance(key,bytes) and len(key)>=32)
    meta=dict(db.execute("SELECT name,value FROM meta"))
    require(meta.get("app")==app and hmac.compare_digest(meta.get("binding",""),
            collector.fingerprint(key,app,b"state",b"v1")),"registry_binding")


def load(db,app,key):
    binding(db,app,key)
    state={}
    previous=ZERO
    count=0
    for number,payload,digest in db.execute(
            "SELECT number,payload,digest FROM organizer_history ORDER BY number"):
        count+=1
        require(count<=MAX_HISTORY and number==count and isinstance(payload,bytes)
                and len(payload)<=MAX_ENTRY_BYTES and isinstance(digest,str)
                and bool(HEX.fullmatch(digest)),"registry_integrity")
        require(hmac.compare_digest(digest,mac(key,app,previous,payload)),"registry_integrity")
        try:
            event=normalized_event(json.loads(payload),app)
            require(canonical(event)==payload,"registry_integrity")
            apply(state,event)
        except (ValueError,TypeError,KeyError,UnicodeError):
            raise RegistryError("registry_integrity") from None
        previous=digest
    head=db.execute("SELECT count,digest FROM organizer_head WHERE id=1").fetchone()
    require(head==(count,previous),"registry_integrity")
    return state,count,previous


def initialize(db,app,key):
    """Explicit administrative setup only; no automatic seed or promotion."""
    try:
        db.execute("BEGIN IMMEDIATE")
        binding(db,app,key)
        db.execute("CREATE TABLE IF NOT EXISTS organizer_history (number INTEGER PRIMARY KEY,payload BLOB NOT NULL,digest TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS organizer_head (id INTEGER PRIMARY KEY CHECK(id=1), count INTEGER NOT NULL,digest TEXT NOT NULL)")
        existing=db.execute("SELECT count,digest FROM organizer_head WHERE id=1").fetchone()
        if existing is None:
            require(db.execute("SELECT count(*) FROM organizer_history").fetchone()[0]==0,
                    "registry_integrity")
            db.execute("INSERT INTO organizer_head VALUES (1,0,?)",(ZERO,))
        load(db,app,key)
        db.commit()
    except Exception:
        db.rollback()
        raise RegistryError("registry_initialization_held") from None


def record(db,app,key,value):
    """Trusted admin-only API; never pass a mail-derived object as authorization.

    A proof fingerprint records a separately checked identity claim. This
    module cannot establish the truth of that claim and grants no mail trust.
    """
    try:
        db.execute("BEGIN IMMEDIATE")
        state,count,previous=load(db,app,key)
        require(count<MAX_HISTORY,"registry_limit")
        event=normalized_event(value,app)
        payload=canonical(event)
        require(len(payload)<=MAX_ENTRY_BYTES,"registry_limit")
        apply(state,event)
        digest=mac(key,app,previous,payload)
        db.execute("INSERT INTO organizer_history VALUES (?,?,?)",(count+1,payload,digest))
        db.execute("UPDATE organizer_head SET count=?,digest=? WHERE id=1",(count+1,digest))
        db.commit()
    except Exception:
        db.rollback()
        raise RegistryError("registry_write_held") from None


def lookup(db,app,key,sender):
    """Exact address match only. Return no organization names or addresses."""
    base={"identityLevel":0,"identityStatus":"unknown","organizationId":None,
          "senderAuthenticated":False,"publicUseVerified":False,"publicationAllowed":False}
    try:
        sender=address(sender)
        db.execute("BEGIN")
        state,_,_=load(db,app,key)
        db.commit()
        for oid,row in state.items():
            if sender in row["organization"]["addresses"]:
                if row["revoked"]:
                    return {**base,"identityStatus":"revoked"}
                return {**base,"identityLevel":row["identityLevel"],
                        "identityStatus":"identified" if row["identityLevel"] else "candidate",
                        "organizationId":oid}
        return base
    except Exception:
        db.rollback()
        return {**base,"identityStatus":"registry_held"}
