"""Durable production transaction journal, local Git CAS only.

The journal ref must ultimately be independently protected on GitHub. No
network writer, credential, schedule or activation is provided here.
Never promote a mutable publication pointer to accepted state without the
independent acceptance role. Pending signed bytes survive process restarts.
"""
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest,encode
from radio_daily_git_lab_transport import LocalGitLabTransport,OID,ZERO
from radio_production_trust import validate_public_pin,verify_release
from radio_production_deterministic_stage import stage_initial
from radio_production_successor_stage import stage_successor,history
from radio_production_local_publication import public_files
from radio_production_state import STATE_REF
from radio_production_cutover_guard import require_sha

META="journal.json"
POINTER="pending/pointer.json"
BODY="pending/body.json"
PATHS={META:65536,POINTER:16384,BODY:10485760}

class Journal:
    def __init__(self,source,*,public_key,key_id,bootstrap_sequence,bootstrap_sha,simulation=False):
        if not isinstance(source,LocalGitLabTransport):
            raise ValueError("local bare journal repository required")
        if type(simulation) is not bool:
            raise ValueError("explicit journal mode required")
        self.simulation=simulation
        self.source=source
        self.public_key=public_key
        self.key_id=key_id
        self.fingerprint=validate_public_pin(public_key,key_id)
        if type(bootstrap_sequence) is not int or bootstrap_sequence<9:
            raise ValueError("invalid bootstrap sequence")
        self.bootstrap_sequence=bootstrap_sequence
        self.bootstrap_sha=require_sha(bootstrap_sha)

    def head(self):
        raw=self.source._git("rev-parse","--verify","--quiet",STATE_REF,allow_missing=True)
        return ZERO if raw is None else raw.decode().strip()

    def anchor(self,record):
        return dict(public_key=self.public_key,key_id=self.key_id,
                    expected_sha=record["sha256"],expected_sequence=record["sequence"])

    def empty(self):
        return dict(schema_version=1,simulation=self.simulation,key_fingerprint=self.fingerprint,
                    bootstrap_sequence=self.bootstrap_sequence,bootstrap_sha256=self.bootstrap_sha,
                    accepted=None,accepted_receipt=None,pending=None)

    @staticmethod
    def commit(value):
        if not isinstance(value,str) or not OID.fullmatch(value) or value==ZERO:
            raise ValueError("invalid journal commit")
        return value

    def validate_record(self,record):
        if set(record)!={"sequence","sha256","commit","pointer_sha256"}:
            raise ValueError("invalid journal release")
        require_sha(record["sha256"])
        require_sha(record["pointer_sha256"])
        self.commit(record["commit"])
        if type(record["sequence"]) is not int or record["sequence"]<self.bootstrap_sequence:
            raise ValueError("invalid journal sequence")
        if record["sequence"]==self.bootstrap_sequence and record["sha256"]!=self.bootstrap_sha:
            raise ValueError("journal bootstrap mismatch")

    def read(self,expected):
        if self.head()!=expected:
            raise ValueError("journal concurrency conflict")
        if expected==ZERO:
            return self.empty(),{}
        self.commit(expected)
        # Reject unrecognized paths, symlinks, submodules and oversized blobs.
        rows=self.source._git("ls-tree","-r","-z",expected).split(b"\0")
        files={}
        for row in rows:
            if not row:
                continue
            meta,path=row.split(b"\t",1)
            mode,kind,oid=meta.decode().split()
            path=path.decode()
            if mode!="100644" or kind!="blob" or path not in PATHS or path in files:
                raise ValueError("unexpected journal path")
            size=int(self.source._git("cat-file","-s",oid))
            if not 0<size<=PATHS[path]:
                raise ValueError("journal file size")
            files[path]=self.source._git("cat-file","blob",oid)
        doc=strict_json(files[META])
        empty=self.empty()
        if set(doc)!=set(empty) or any(doc[k]!=empty[k] for k in empty if k not in ("accepted","accepted_receipt","pending")):
            raise ValueError("journal trust anchor mismatch")
        accepted,pending=doc["accepted"],doc["pending"]
        if accepted is not None:
            self.validate_record(accepted)
            self.validate_receipt(doc["accepted_receipt"],accepted)
        elif doc["accepted_receipt"] is not None:
            raise ValueError("orphan acceptance receipt")
        if pending is None:
            if set(files)!={META} or accepted is None:
                raise ValueError("invalid accepted journal inventory")
        else:
            if set(files)!=set(PATHS) or set(pending)!={"release","parent","resource_commit","manifest_sha256"}:
                raise ValueError("incomplete pending journal")
            record=pending["release"]
            self.validate_record(record)
            self.commit(pending["resource_commit"])
            require_sha(pending["manifest_sha256"])
            parent=ZERO if accepted is None else accepted["commit"]
            seq=self.bootstrap_sequence if accepted is None else accepted["sequence"]+1
            if (pending["parent"]!=parent or record["sequence"]!=seq
                or len({parent,pending["resource_commit"],record["commit"]})!=3
                or digest(files[POINTER])!=record["pointer_sha256"]):
                raise ValueError("pending journal predecessor mismatch")
            verify_release(files[POINTER],files[BODY],**self.anchor(record))
        if self.head()!=expected:
            raise ValueError("journal changed during read")
        return doc,files

    def _swap(self,expected,doc,payload):
        files=dict(payload,**{META:encode(doc)})
        commit=self.source._stage(files,expected)
        self.source._verify_tree(commit,files)
        if self.head()!=expected:
            raise ValueError("journal concurrency conflict")
        self.source._git("update-ref",STATE_REF,commit,expected)
        self.read(commit)
        return commit

    def begin(self,expected,publication_source,accepted_files,pointer,body,objects,*,manifest_sha256):
        """Register exact signed bytes and deterministic commits BEFORE transport.
        Caller must already have completed the protected signature gate.
        """
        doc,files=self.read(expected)
        require_sha(manifest_sha256)
        prior=doc["accepted"]
        p=strict_json(pointer)
        release=dict(sequence=p["release_sequence"],sha256=digest(body),
                     pointer_sha256=digest(pointer),commit="")
        anchor=self.anchor(release)
        verify_release(pointer,body,**anchor)
        if prior is None:
            if release["sequence"]!=self.bootstrap_sequence or release["sha256"]!=self.bootstrap_sha or accepted_files:
                raise ValueError("initial journal release mismatch")
            resource,final=stage_initial(publication_source,pointer,body,objects,anchor=anchor)
            parent=ZERO
        else:
            parent=prior["commit"]
            old=self.anchor(prior)
            if digest(accepted_files.get("pointer.json",b""))!=prior["pointer_sha256"]:
                raise ValueError("accepted pointer changed")
            resource,final=stage_successor(publication_source,parent,accepted_files,pointer,body,objects,
                    old_anchor=old,new_anchor=anchor,bootstrap_sequence=self.bootstrap_sequence,
                    bootstrap_sha=self.bootstrap_sha)
        release["commit"]=final
        pending=dict(release=release,parent=parent,resource_commit=resource,manifest_sha256=manifest_sha256)
        if doc["pending"] is not None:
            if doc["pending"]!=pending or files[POINTER]!=pointer or files[BODY]!=body:
                raise ValueError("pending transaction must be resumed, not replaced")
            return expected
        doc["pending"]=pending
        return self._swap(expected,doc,{POINTER:pointer,BODY:body})

    def resume(self,expected,publication_head):
        doc,files=self.read(expected)
        p=doc["pending"]
        if p is None:
            if publication_head!=(doc["accepted"]["commit"] if doc["accepted"] else ZERO):
                raise ValueError("publication head differs from accepted state")
            return dict(action="collect",accepted=doc["accepted"])
        phases={p["parent"]:"transfer",p["resource_commit"]:"resume_transfer",
                p["release"]["commit"]:"readback"}
        if publication_head not in phases:
            raise ValueError("unknown production head; hold transaction")
        return dict(action=phases[publication_head],pending=p,
                    pointer=files[POINTER],body=files[BODY])

    def validate_receipt(self,receipt,record,*,length=None):
        if (not isinstance(receipt,dict) or receipt.get("simulated",False) is not self.simulation
            or receipt.get("remote_readback_verified") is not True
            or receipt.get("public_bytes_verified") is not True or receipt.get("signature_verified") is not True
            or receipt.get("commit")!=record["commit"] or receipt.get("sha256")!=record["sha256"]
            or receipt.get("sequence")!=record["sequence"]
            or type(receipt.get("length")) is not int or not 0<receipt["length"]<=10485760
            or (length is not None and receipt["length"]!=length)
            or receipt.get("public_key_sha256")!=self.fingerprint):
            raise ValueError("independent acceptance incomplete")

    def accept(self,expected,*,read_head,verify_independent):
        """Only the trusted independent reader supplies the acceptance callback.
        This local method does not confer remote permission or attest network I/O.
        """
        doc,files=self.read(expected)
        p=doc["pending"]
        if p is None:
            raise ValueError("no pending transaction")
        record=p["release"]
        if read_head()!=record["commit"]:
            raise ValueError("pending final ref not visible")
        receipt=verify_independent(p,files[POINTER],files[BODY],self.anchor(record))
        self.validate_receipt(receipt,record,length=len(files[BODY]))
        if read_head()!=record["commit"]:
            raise ValueError("publication head changed during acceptance")
        doc["accepted"]=record
        doc["accepted_receipt"]=receipt
        doc["pending"]=None
        return self._swap(expected,doc,{})

    def accepted_snapshot(self,expected,files,publication_source):
        doc,_=self.read(expected)
        record=doc["accepted"]
        if record is None:
            raise ValueError("no independently accepted production release")
        publication_source._verify_tree(record["commit"],files)
        if digest(files.get("pointer.json",b""))!=record["pointer_sha256"]:
            raise ValueError("accepted pointer mismatch")
        self.validate_receipt(doc["accepted_receipt"],record,length=len(files["releases/"+record["sha256"]+".json"]))
        history(files,anchor=self.anchor(record),bootstrap_sequence=self.bootstrap_sequence,
                bootstrap_sha=self.bootstrap_sha)
        return self.anchor(record),record["commit"]
