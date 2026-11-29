"""Durable collection checkpoint, independent of expiring Actions artifacts.

Local Git contract only. The eventual remote must be a separate private
repository; observation history must not be copied to a public branch.
No credentials, network writes, signature or publication authorization.
"""
from radio_daily_git_lab_transport import LocalGitLabTransport,OID,ZERO
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest,encode
from radio_production_collection_archive import NAMES,MANIFEST,check_reports
from radio_production_cutover_guard import require_sha
from radio_stream_recheck_ledger import parse_day

REF="refs/heads/radio-observations"
META="checkpoint.json"
MAX_FILE=12*1024*1024
MAX_TOTAL=128*1024*1024

def validate_archive(files,raw,*,day,allowed_shas):
    day=parse_day(day)
    if set(files)!=set(NAMES) or any(not isinstance(v,bytes) or not 0<len(v)<=MAX_FILE for v in files.values()):
        raise ValueError("invalid observation inventory")
    if sum(map(len,files.values()))>MAX_TOTAL or not isinstance(raw,bytes) or not 0<len(raw)<=65536:
        raise ValueError("observation archive budget")
    m=strict_json(raw)
    if encode(m)!=raw or set(m)!={"schema_version","mode","baseline_sha256","scan_date","source_run_id","code_sha","publication_allowed","files"}:
        raise ValueError("noncanonical observation manifest")
    require_sha(m["baseline_sha256"])
    require_sha(m["code_sha"],OID)
    if (m["schema_version"]!=1 or m["mode"]!="isolated_unsigned_rehearsal"
        or m["publication_allowed"] is not False or m["code_sha"] not in allowed_shas
        or type(m["source_run_id"]) is not int or m["source_run_id"]<1 or parse_day(m["scan_date"])>day
        or m["files"]!={n:dict(sha256=digest(v),length=len(v)) for n,v in sorted(files.items())}):
        raise ValueError("unreviewed or damaged observation archive")
    check_reports(files,sha=m["baseline_sha256"],day=m["scan_date"])
    return m

class Checkpoint:
    def __init__(self,source,*,allowed_shas,simulation=False):
        if not isinstance(source,LocalGitLabTransport) or type(simulation) is not bool:
            raise ValueError("reviewed local bare store required")
        self.source=source
        self.allowed=set(allowed_shas)
        self.simulation=simulation
        if not self.allowed or len(self.allowed)>32:
            raise ValueError("explicit reviewed observation revisions required")
        for sha in self.allowed:
            require_sha(sha,OID)

    def head(self):
        raw=self.source._git("rev-parse","--verify","--quiet",REF,allow_missing=True)
        return ZERO if raw is None else raw.decode().strip()

    def read(self,expected,*,day):
        if self.head()!=expected:
            raise ValueError("observation checkpoint concurrency conflict")
        if expected==ZERO:
            return None,{},None
        require_sha(expected,OID)
        sizes={META:65536,MANIFEST:65536,**{n:MAX_FILE for n in NAMES}}
        files={}
        for row in self.source._git("ls-tree","-r","-z",expected).split(b"\0"):
            if not row:
                continue
            meta,path=row.split(b"\t",1)
            mode,kind,oid=meta.decode().split()
            name=path.decode()
            if mode!="100644" or kind!="blob" or name not in sizes or name in files:
                raise ValueError("unexpected observation checkpoint path")
            size=int(self.source._git("cat-file","-s",oid))
            if not 0<size<=sizes[name]:
                raise ValueError("invalid observation checkpoint size")
            files[name]=self.source._git("cat-file","blob",oid)
        if set(files)!=set(sizes):
            raise ValueError("incomplete observation checkpoint")
        raw=files.pop(MANIFEST)
        meta=strict_json(files.pop(META))
        m=validate_archive(files,raw,day=day,allowed_shas=self.allowed)
        expected_meta=dict(schema_version=1,simulation=self.simulation,manifest_sha256=digest(raw),
             baseline_sha256=m["baseline_sha256"],source_run_id=m["source_run_id"],scan_date=m["scan_date"],
             code_sha=m["code_sha"])
        if meta!=expected_meta or self.head()!=expected:
            raise ValueError("checkpoint identity or mode mismatch")
        return meta,files,raw

    def save(self,expected,files,raw,*,day,baseline_sha,run_id,code_sha):
        meta,prior,prior_raw=self.read(expected,day=day)
        m=validate_archive(files,raw,day=day,allowed_shas=self.allowed)
        if (m["baseline_sha256"]!=baseline_sha or m["source_run_id"]!=run_id or m["code_sha"]!=code_sha):
            raise ValueError("checkpoint does not bind reviewed collection")
        if meta is not None:
            if run_id==meta["source_run_id"]:
                if raw!=prior_raw or files!=prior:
                    raise ValueError("same collection run changed bytes")
                return expected
            if run_id<meta["source_run_id"] or m["scan_date"]<meta["scan_date"]:
                raise ValueError("observation checkpoint rollback")
        next_meta=dict(schema_version=1,simulation=self.simulation,manifest_sha256=digest(raw),
                baseline_sha256=baseline_sha,source_run_id=run_id,scan_date=m["scan_date"],code_sha=code_sha)
        payload=dict(files,**{META:encode(next_meta),MANIFEST:raw})
        commit=self.source._stage(payload,expected)
        self.source._verify_tree(commit,payload)
        if self.head()!=expected:
            raise ValueError("observation checkpoint concurrency conflict")
        self.source._git("update-ref",REF,commit,expected)
        self.read(commit,day=day)
        return commit

def select_checkpoint(store,expected,*,day,latest_successful,baseline_sha):
    """No fallback to an older checkpoint if the newest reviewed run is absent."""
    meta,files,raw=store.read(expected,day=day)
    if meta is None:
        raise ValueError("durable observation checkpoint absent")
    if (meta["source_run_id"]!=latest_successful["id"] or meta["code_sha"]!=latest_successful["head_sha"]
        or meta["baseline_sha256"]!=baseline_sha):
        raise ValueError("durable checkpoint differs from latest reviewed successful collection")
    return files,strict_json(raw)
